"""Deploy the isolated demo namespace from locally built images; no production context.

Requires an already-running kind or minikube cluster. The script refuses other
contexts. It creates Kubernetes Secrets without printing their values.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess

NAMESPACE='tutordesk-demo'
ROOT=Path(__file__).resolve().parents[1]


def settings():
    values={}
    path=ROOT/'.env'
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip() and not line.lstrip().startswith('#') and '=' in line:
                key,value=line.split('=',1);values[key.strip()]=value.strip().strip('"\'')
    values.update(os.environ)
    for key in ('DEMO_DATABASE_PASSWORD','TUTORDESK_JWT_SECRET','TUTORDESK_SECRET_KEY','TUTORDESK_DEMO_PASSWORD'):
        if not values.get(key):raise SystemExit('Run python scripts/setup_microservices.py first')
    return values


def manifest(values):
    resources=[{'apiVersion':'v1','kind':'Namespace','metadata':{'name':NAMESPACE}}]
    def add(kind,name,spec=None,**extra):
        item={'apiVersion':'apps/v1' if kind in ('Deployment','StatefulSet') else 'v1','kind':kind,
              'metadata':{'name':name,'namespace':NAMESPACE},**extra}
        if spec is not None:item['spec']=spec
        resources.append(item)
    add('Secret','demo-secrets',type='Opaque',stringData={k:values[k] for k in
        ('DEMO_DATABASE_PASSWORD','TUTORDESK_JWT_SECRET','TUTORDESK_SECRET_KEY','TUTORDESK_DEMO_PASSWORD')})
    def secret(name,key):return {'name':name,'valueFrom':{'secretKeyRef':{'name':'demo-secrets','key':key}}}
    def env(name,value):return {'name':name,'value':value}
    for database in ('app','academic','billing','documents','identity'):
        name=database+'-db';labels={'app':name}
        add('Service',name,{'clusterIP':'None','selector':labels,'ports':[{'port':5432,'targetPort':5432}]})
        add('StatefulSet',name,{
            'serviceName':name,'replicas':1,'selector':{'matchLabels':labels},
            'template':{'metadata':{'labels':labels},'spec':{'containers':[{
                'name':'postgres','image':'postgres:16','ports':[{'containerPort':5432}],
                'env':[env('POSTGRES_USER','tutordesk'),env('POSTGRES_DB','tutordesk'),
                       secret('POSTGRES_PASSWORD','DEMO_DATABASE_PASSWORD'),
                       env('PGDATA','/var/lib/postgresql/data/pgdata')],
                'readinessProbe':{'exec':{'command':['pg_isready','-U','tutordesk','-d','tutordesk']},'periodSeconds':3},
                'resources':{'requests':{'cpu':'25m','memory':'64Mi'},'limits':{'memory':'256Mi'}},
                'volumeMounts':[{'name':'data','mountPath':'/var/lib/postgresql/data'}]}]}},
            'volumeClaimTemplates':[{'metadata':{'name':'data'},'spec':{'accessModes':['ReadWriteOnce'],
                'resources':{'requests':{'storage':'1Gi'}}}}]})
    for service in ('academic','billing','documents','identity','web'):
        port=5000 if service=='web' else 8000;labels={'app':service}
        database='app' if service=='web' else service
        # Kubernetes expands $(NAME) references in dependent environment values.
        variables=[secret('DEMO_DATABASE_PASSWORD','DEMO_DATABASE_PASSWORD'),
            env('DATABASE_URL',f'postgresql://tutordesk:$(DEMO_DATABASE_PASSWORD)@{database}-db:5432/tutordesk'),
            secret('TUTORDESK_JWT_SECRET','TUTORDESK_JWT_SECRET')]
        if service in ('identity','web'):variables.append(env('ACADEMIC_URL','http://academic:8000'))
        if service=='web':
            variables += [secret('TUTORDESK_SECRET_KEY','TUTORDESK_SECRET_KEY'),
                secret('TUTORDESK_DEMO_PASSWORD','TUTORDESK_DEMO_PASSWORD'),env('TUTORDESK_HTTPS','0')]
            for name in ('identity','documents','billing'):
                variables.append(env(name.upper()+'_URL','http://'+name+':8000'))
            for name in ('academic','identity','billing'):
                variables.append(env(name.upper()+'_DATABASE_URL',f'postgresql://tutordesk:$(DEMO_DATABASE_PASSWORD)@{name}-db:5432/tutordesk'))
        add('Service',service,{'selector':labels,'ports':[{'port':port,'targetPort':port}]})
        add('Deployment',service,{'replicas':1,'minReadySeconds':3,'selector':{'matchLabels':labels},
            'strategy':{'type':'Recreate'},'template':{'metadata':{'labels':labels},'spec':{'containers':[{
                'name':service,'image':f'tutordesk-{service}:demo','imagePullPolicy':'Never',
                'env':variables,'ports':[{'containerPort':port}],
                'startupProbe':{'httpGet':{'path':'/health/ready','port':port},'periodSeconds':3,'failureThreshold':80},
                'readinessProbe':{'httpGet':{'path':'/health/ready','port':port},'periodSeconds':5},
                'livenessProbe':{'tcpSocket':{'port':port},'periodSeconds':15},
                'resources':{'requests':{'cpu':'50m','memory':'64Mi'},'limits':{'memory':'384Mi'}}}]} }})
    return {'apiVersion':'v1','kind':'List','items':resources}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--apply',action='store_true',required=True);parser.parse_args()
    context=subprocess.check_output(['kubectl','config','current-context'],text=True).strip()
    if context!='minikube' and not context.startswith('kind-'):
        raise SystemExit('Refusing to modify a non-demo Kubernetes context. Select minikube or kind first.')
    payload=json.dumps(manifest(settings()))
    subprocess.run(['kubectl','apply','-f','-'],input=payload,text=True,check=True)
    for database in ('app','academic','billing','documents','identity'):
        subprocess.run(['kubectl','-n',NAMESPACE,'rollout','status','statefulset/'+database+'-db','--timeout=240s'],check=True)
    for service in ('academic','billing','documents','identity','web'):
        subprocess.run(['kubectl','-n',NAMESPACE,'rollout','status','deployment/'+service,'--timeout=240s'],check=True)
    subprocess.run(['kubectl','-n',NAMESPACE,'exec','deployment/web','--','python','scripts/seed_microservices.py','--allow-demo-seed'],check=True)
    subprocess.run(['kubectl','-n',NAMESPACE,'exec','deployment/web','--','python','scripts/smoke_microservices.py'],check=True)
    print('Verified Kubernetes demo. Open it with: kubectl -n tutordesk-demo port-forward service/web 5000:5000')


if __name__=='__main__':main()
