import importlib, traceback, sys, os
proj_root = os.getcwd()
if proj_root not in sys.path:
    sys.path.insert(0, proj_root)

try:
    m = importlib.import_module('updatepy')
    from updatepy import app, db, Cart
    print('Imported updatepy OK')
    with app.test_client() as c:
        resp = c.get('/add_to_cart/12')
        print('STATUS:', resp.status_code)
        print('LOCATION:', resp.headers.get('Location'))
        data = resp.get_data(as_text=True)
        print('LENGTH:', len(data))
        # Show current cart rows for user_id if any (anonymous session stored in cookie, show DB rows)
        try:
            rows = db.session.execute('SELECT id,user_id,book_id,quantity FROM cart').fetchall()
            print('DB cart rows:')
            for r in rows:
                print(r)
        except Exception as e:
            print('DB read failed:', e)
except Exception:
    traceback.print_exc()
