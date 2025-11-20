import importlib, traceback, sys, os
proj_root = os.getcwd()
if proj_root not in sys.path:
    sys.path.insert(0, proj_root)

try:
    m = importlib.import_module('updatepy')
    print('Imported updatepy OK')
    from updatepy import app
    with app.test_client() as c:
        r = c.get('/')
        print('/', r.status_code, 'len=', len(r.get_data(as_text=True)))
        r2 = c.get('/cart')
        print('/cart', r2.status_code, 'len=', len(r2.get_data(as_text=True)))
except Exception:
    traceback.print_exc()
