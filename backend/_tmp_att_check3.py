from sqlalchemy import text
from trishul_api.config import get_settings
from trishul_api.db.engine import create_db_engine
from trishul_api.secrets import create_secret_provider

eng = create_db_engine(get_settings(), create_secret_provider(get_settings()))
sql = """
SELECT id, work_date, days, status, source_regularization_id
FROM hr.comp_off_credit
WHERE employee_id = 17
"""
with eng.connect() as c:
    try:
        rows = c.execute(text(sql)).all()
        print(rows or "(none)")
    except Exception as exc:
        print(type(exc).__name__, str(exc).splitlines()[0])
