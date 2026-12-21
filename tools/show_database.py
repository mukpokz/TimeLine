from pathlib import Path
import sys
from psycopg import sql

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from planner import Planner

planner=Planner()
with planner.connection() as db:
    print('PostgreSQL:',db.execute('SELECT version() AS version').fetchone()['version'])
    for name in ('users', 'tasks', 'task_attachments', 'analyses', 'activity', 'ai_requests', 'password_resets'):
        count=db.execute(sql.SQL('SELECT COUNT(*) AS n FROM {}').format(sql.Identifier(name))).fetchone()['n']
        print(name,count)
    print('Пароли, соли и коды не выводятся.')
