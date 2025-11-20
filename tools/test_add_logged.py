import importlib, traceback, sys, os
proj_root = os.getcwd()
if proj_root not in sys.path:
    sys.path.insert(0, proj_root)

try:
    m = importlib.import_module('updatepy')
    from updatepy import app, db, User, Cart
    print('Imported updatepy OK')
    with app.app_context():
        user = User.query.first()
        if not user:
            user = User(email='test@example.com', password='fakehash')
            db.session.add(user)
            db.session.commit()
            print('Created test user id=', user.id)
        else:
            print('Found user id=', user.id)

    with app.test_client() as c:
        # set session user_id
        with c.session_transaction() as sess:
            sess['user_id'] = user.id
        # call add_to_cart twice
        for i in range(2):
            r = c.get('/add_to_cart/12')
            print('add attempt', i+1, 'status', r.status_code)
        # inspect cart rows for this user/book
        with app.app_context():
            rows = Cart.query.filter_by(user_id=user.id, book_id=12).all()
            print('Cart rows for user/book=12: count=', len(rows))
            for row in rows:
                print('row id', row.id, 'qty', getattr(row, 'quantity', None))

except Exception:
    traceback.print_exc()
