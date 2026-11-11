import pytest
from scripts.db_migrate import migration_plan,transaction_body


def make_files(tmp_path,*names):
    for name in names:
        (tmp_path/name).write_text('-- test\nBEGIN;\nSELECT 1;\nCOMMIT;\n')


def test_only_one_incompatible_td8_definition_is_applied(tmp_path):
    make_files(tmp_path,'001_init_schema.sql','002_td8_availability.sql',
               '002_td8_available_places.sql','003_td9_enrollment.sql')
    assert [p.name for p in migration_plan(tmp_path)]==[
        '001_init_schema.sql','002_td8_available_places.sql','003_td9_enrollment.sql']
    assert [p.name for p in migration_plan(tmp_path,'002_td8_availability.sql')][1]=='002_td8_availability.sql'


def test_alternate_only_and_td3_only_work(tmp_path):
    make_files(tmp_path,'001_init_schema.sql')
    assert len(migration_plan(tmp_path))==1
    make_files(tmp_path,'002_td8_availability.sql')
    assert len(migration_plan(tmp_path))==2


def test_bad_selection_and_unknown_duplicate_are_rejected(tmp_path):
    make_files(tmp_path,'001_init_schema.sql','001_other.sql')
    with pytest.raises(ValueError,match='Duplicate'):
        migration_plan(tmp_path)
    with pytest.raises(ValueError,match='not present'):
        migration_plan(tmp_path,'002_td8_availability.sql')


def test_outer_transaction_is_removed_but_function_body_preserved():
    source='-- heading\nBEGIN;\nCREATE FUNCTION test() RETURNS void AS $$\nBEGIN\nRETURN;\nEND;\n$$ LANGUAGE plpgsql;\nCOMMIT;\n'
    body=transaction_body(source)
    assert body.startswith('-- heading')
    assert 'BEGIN\nRETURN;' in body
    assert 'COMMIT;' not in body
    with pytest.raises(ValueError):
        transaction_body('SELECT 1;')


def test_empty_migration_folder_is_an_error(tmp_path):
    with pytest.raises(ValueError,match='No team SQL'):
        migration_plan(tmp_path)
