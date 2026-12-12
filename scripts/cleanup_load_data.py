"""Delete load-test executions (external_id LIKE 'load-%') from the live DB.
Run a backup first (loop backup create). Prints counts before/after."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app.db import make_engine
from app import models
from sqlalchemy.orm import sessionmaker

uri = open(os.path.join(os.path.dirname(__file__), "..", "pg_uri_live.txt")).read().strip()
db = sessionmaker(bind=make_engine(uri))()
rows = db.query(models.Execution).filter(models.Execution.external_id.like("load-%")).all()
ids = [r.id for r in rows]
print(f"found {len(ids)} load-test executions")
if ids:
    db.query(models.Event).filter(models.Event.execution_id.in_(ids)).delete(synchronize_session=False)
    db.query(models.Span).filter(models.Span.execution_id.in_(ids)).delete(synchronize_session=False)
    db.query(models.Execution).filter(models.Execution.id.in_(ids)).delete(synchronize_session=False)
    db.commit()
total = db.query(models.Execution).count()
print(f"deleted {len(ids)}; executions remaining: {total}")
db.close()
