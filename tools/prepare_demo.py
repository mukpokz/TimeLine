from pathlib import Path
import sys

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from planner import Planner
from demo_data import load_examples

planner=Planner()
if planner.is_first_run():
    planner.register('demo_admin','TimeLine2026!','TimeLine2026!','Демонстрационный администратор')
    planner.register('demo_student','TimeLine2026!','TimeLine2026!','Демонстрационный студент')
    blocked=planner.register('demo_blocked','TimeLine2026!','TimeLine2026!','Заблокированный аккаунт')
    planner.login('demo_admin','TimeLine2026!')
    planner.set_blocked(blocked,True)
    load_examples(planner)
    planner.login('demo_student','TimeLine2026!')
    load_examples(planner)
    planner.logout()
    print('Демонстрационные данные созданы в PostgreSQL.')
else:
    print('В базе уже есть аккаунты. Данные оставлены без изменений.')
