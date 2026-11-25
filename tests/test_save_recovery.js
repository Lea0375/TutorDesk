const {test} = require('node:test');
const assert = require('node:assert/strict');
const {SaveRecovery} = require('../tutordesk_app/static/save_recovery.js');
const id = '12345678-1234-4234-8234-123456789abc';
const response = data => ({ok:true, status:200, json:async()=>data});
function setup(fetcher, storage = new Map()) {
  const adapter = {getItem:k=>storage.get(k)||null, setItem:(k,v)=>storage.set(k,v), removeItem:k=>storage.delete(k)};
  const controller = new SaveRecovery({storage:adapter, key:'staff:center:enrollment', id, kind:'enrollment', fetcher});
  return {controller, storage, adapter};
}
test('lost reply blocks another save and restart recovers the same submission', async () => {
  let requests = 0;
  const first = setup(async () => {requests++; throw Error('reply lost');});
  await first.controller.save(new Map(), '/enrollment');
  assert.equal(first.controller.state,'unconfirmed');
  await first.controller.save(new Map(), '/enrollment');
  assert.equal(requests,1);
  const second = setup(async url => {
    assert.equal(url,`/api/submissions/enrollment/${id}`);
    return response({state:'saved',url:'/enrollments/existing'});
  }, first.storage);
  assert.equal(second.controller.state,'unconfirmed');
  assert.equal(second.controller.id,id);
  await second.controller.reconcile();
  assert.equal(second.controller.state,'saved');
  assert.equal(second.storage.size,0);
});
test('not-saved reconciliation permits a manual retry with the original ID', async () => {
  const state = setup(async () => {throw Error('offline');});
  await state.controller.save(new Map(),'/enrollment');
  state.controller.fetcher = async () => response({state:'retry',retry_allowed:true});
  await state.controller.reconcile();
  assert.equal(state.controller.state,'retry');
  const body = new Map();
  state.controller.fetcher = async () => response({state:'saved',url:'/enrollments/one'});
  await state.controller.save(body,'/enrollment');
  assert.equal(body.get('submission_id'),id);
  assert.equal(state.controller.state,'saved');
});
test('unavailable, in-flight and login responses never allow retry', async () => {
  for (const answer of [()=>{throw Error('offline');},async()=>response({state:'unconfirmed'}),
      async()=>({ok:false,status:503,json:async()=>({error:'Unavailable'})}),
      async()=>({ok:true,status:200,json:async()=>{throw Error('HTML login page');}})]) {
    const state = setup(async()=>{throw Error('lost');});
    await state.controller.save(new Map(),'/enrollment');
    state.controller.fetcher = answer;
    await state.controller.reconcile();
    assert.equal(state.controller.state,'unconfirmed');
    assert.equal(state.storage.size,1);
  }
});
test('storage failure prevents sending an unrecoverable save',async()=>{
  let sent=false;
  const c = new SaveRecovery({storage:{getItem:()=>null,setItem:()=>{throw Error('blocked');}},
      key:'key',id,kind:'class',fetcher:async()=>{sent=true;}});
  await c.save(new Map(),'/classes/new');
  assert.equal(c.state,'blocked');
  assert.equal(sent,false);
});
test('server validation is a confirmed rejection, allowing correction',async()=>{
  const state = setup(async()=>({ok:false,status:422,json:async()=>({state:'rejected',error:'Parent contact is required'})}));
  await state.controller.save(new Map(),'/enrollment');
  assert.equal(state.controller.state,'rejected');
  assert.equal(state.storage.size,0);
});
