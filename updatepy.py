from flask import Flask, render_template, request, redirect, url_for, session, flash
from datetime import datetime
import os
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)
app.secret_key = "secret123"
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///bookstore.db'
# initialize SQLAlchemy with the Flask app
db = SQLAlchemy(app)

# --- Models --- #
class Book(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    price = db.Column(db.Float, nullable=False)
    category = db.Column(db.String(100), nullable=True)
    image = db.Column(db.String(200), nullable=True)

    def __repr__(self):
        return f"<Book {self.title}>"


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(200), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    avatar = db.Column(db.String(200), nullable=True, default=None)

    def __repr__(self):
        return f"<User {self.email}>"


class Cart(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    book_id = db.Column(db.Integer, db.ForeignKey('book.id'), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)

    user = db.relationship('User', backref=db.backref('cart_items', lazy=True))
    book = db.relationship('Book')

    def __repr__(self):
        return f"<Cart user={self.user_id} book={self.book_id}>"


# Ensure the SQLite `cart` table has a `quantity` column and that old
# multiple-rows-per-(user,book) data is consolidated into a single row
# with the summed quantity. This runs at import time so the model and
# queries can safely assume the column exists.
def _ensure_cart_quantity_column():
    # This implementation uses a raw DB-API connection to perform schema
    # changes so it's less likely to be affected by SQLAlchemy execution
    # semantics. It also raises fewer silent exceptions so callers can
    # retry if needed. The function is safe to call repeatedly.
    try:
        conn = db.engine.raw_connection()
    except Exception:
        # Can't get raw connection (DB not ready) — caller should continue
        return

    try:
        cur = conn.cursor()
        cur.execute("PRAGMA table_info('cart')")
        cols = [r[1] for r in cur.fetchall()]
        if not cols:
            return
        if 'quantity' in cols:
            return

        # Try ALTER TABLE first
        try:
            cur.execute("ALTER TABLE cart ADD COLUMN quantity INTEGER DEFAULT 1")
            conn.commit()
            # Consolidate duplicates if present
            try:
                cur.execute("SELECT user_id, book_id, COUNT(*) as cnt FROM cart GROUP BY user_id, book_id")
                agg = cur.fetchall()
                if agg:
                    # Read all rows, delete and re-insert aggregated rows
                    cur.execute("DELETE FROM cart")
                    for row in agg:
                        user_id, book_id, cnt = row[0], row[1], row[2]
                        cur.execute("INSERT INTO cart (user_id, book_id, quantity) VALUES (?, ?, ?)", (user_id, book_id, cnt))
                    conn.commit()
            except Exception:
                # If aggregation fails, continue; fallback will try other strategies
                pass
        except Exception:
            # Fallback: create new aggregated table and swap
            try:
                cur.execute("SELECT user_id, book_id, COUNT(*) as cnt FROM cart GROUP BY user_id, book_id")
                agg = cur.fetchall()
                cur.execute("CREATE TABLE IF NOT EXISTS cart_new (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, book_id INTEGER, quantity INTEGER DEFAULT 1)")
                for row in agg:
                    user_id, book_id, cnt = row[0], row[1], row[2]
                    cur.execute("INSERT INTO cart_new (user_id, book_id, quantity) VALUES (?, ?, ?)", (user_id, book_id, cnt))
                cur.execute("DROP TABLE cart")
                cur.execute("ALTER TABLE cart_new RENAME TO cart")
                conn.commit()
            except Exception:
                # If all else fails, leave the DB as-is and let callers handle errors
                try:
                    conn.rollback()
                except Exception:
                    pass
    finally:
        try:
            cur.close()
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass


# Inject the currently-logged-in user into all templates as `current_user`
@app.context_processor
def inject_current_user():
    user = None
    try:
        if 'user_id' in session:
            user = User.query.get(session['user_id'])
    except Exception:
        user = None
    # detect a default avatar file in static/uploads
    def find_default_avatar():
        uploads = os.path.join(app.root_path, 'static', 'uploads')
        candidates = ['default_avatar.svg', 'default_avatar.png', 'default_avatar.jpg', 'default_avatar.jpeg']
        for c in candidates:
            path = os.path.join(uploads, c)
            if os.path.exists(path):
                return f'uploads/{c}'
        # final fallback to the svg name (might be missing)
        return 'uploads/default_avatar.svg'

    return dict(current_user=user, default_avatar=find_default_avatar())


# Profile page: view and upload avatar
@app.route('/profile', methods=['GET', 'POST'])
def profile():
    if 'user_id' not in session:
        flash('Please sign in to access your profile.', 'info')
        return redirect(url_for('login', next=url_for('profile')))
    user = User.query.get(session['user_id'])
    if request.method == 'POST':
        # handle avatar upload
        if 'avatar' in request.files:
            f = request.files['avatar']
            if f and f.filename:
                filename = secure_filename(f.filename)
                upload_dir = os.path.join(app.root_path, 'static', 'uploads')
                os.makedirs(upload_dir, exist_ok=True)
                unique = f"{int(datetime.utcnow().timestamp())}_{filename}"
                save_path = os.path.join(upload_dir, unique)
                f.save(save_path)
                # store relative path inside static/
                user.avatar = f"uploads/{unique}"
                db.session.add(user)
                db.session.commit()
                flash('Profile picture updated.', 'success')
                return redirect(url_for('profile'))
    return render_template('profile.html', user=user)


# Run the migration at import time so routes that reference `quantity`
# don't fail with "no such column" errors.
_ensure_cart_quantity_column()


def _ensure_user_avatar_column():
    """Ensure the `user` table has an `avatar` column. Safe to run repeatedly.

    Uses a raw DB-API connection to ALTER the table if needed.
    """
    try:
        conn = db.engine.raw_connection()
    except Exception:
        return
    try:
        cur = conn.cursor()
        cur.execute("PRAGMA table_info('user')")
        cols = [r[1] for r in cur.fetchall()]
        if not cols:
            return
        if 'avatar' in cols:
            return
        try:
            cur.execute("ALTER TABLE user ADD COLUMN avatar TEXT")
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
    finally:
        try:
            cur.close()
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass


# Ensure user.avatar exists so queries (login/register) don't fail
_ensure_user_avatar_column()




# ---------------- ROUTES ---------------- #

@app.route('/')
def home():
    books = Book.query.filter_by(category='Home').all()
    return render_template('index.html', books=books)

@app.route('/newarrivals')
def new_arrivals():
    books = Book.query.filter_by(category='New Arrivals').all()
    return render_template('newarrivals.html', books=books)

@app.route('/manga')
def manga():
    books = Book.query.filter_by(category='Manga').all()
    return render_template('manga.html', books=books)


@app.route('/book/<int:book_id>')
def book_detail(book_id):
    book = Book.query.get_or_404(book_id)
    return render_template('book.html', book=book)

@app.route('/cart')
def cart():
    _ensure_cart_quantity_column()
    items_data = []
    # If user is logged in, load cart items from DB
    if 'user_id' in session:
        cart_items = Cart.query.filter_by(user_id=session['user_id']).all()
        for ci in cart_items:
            items_data.append({'book': ci.book, 'qty': ci.quantity or 1})
    else:
        # load cart from session for anonymous users
        sess_cart = session.get('cart', [])
        for entry in sess_cart:
            book = Book.query.get(entry.get('book_id'))
            if book:
                items_data.append({'book': book, 'qty': entry.get('qty', 1)})
    # compute total
    total = sum((it['book'].price or 0) * (it.get('qty', 1) or 1) for it in items_data)
    return render_template('cart.html', items=items_data, total=total)

@app.route('/add_to_cart/<int:book_id>')
def add_to_cart(book_id):
    # Ensure DB schema is up-to-date before touching Cart rows
    _ensure_cart_quantity_column()
    # Pre-checkout behavior: allow anonymous session cart and DB-backed cart
    if 'user_id' in session:
        # If an entry exists, increment its quantity; otherwise create one row
        existing = Cart.query.filter_by(user_id=session['user_id'], book_id=book_id).first()
        if existing:
            existing.quantity = (existing.quantity or 0) + 1
            db.session.add(existing)
        else:
            db.session.add(Cart(user_id=session['user_id'], book_id=book_id, quantity=1))
        db.session.commit()
        return redirect(url_for('cart'))
    else:
        sess_cart = session.get('cart', [])
        # find existing entry
        found = False
        for entry in sess_cart:
            if entry.get('book_id') == book_id:
                entry['qty'] = entry.get('qty', 1) + 1
                found = True
                break
        if not found:
            sess_cart.append({'book_id': book_id, 'qty': 1})
        session['cart'] = sess_cart
        return redirect(url_for('cart'))


@app.route('/add_to_cart_by_title', methods=['POST', 'GET'])
def add_to_cart_by_title():
    title = request.values.get('title')
    if not title:
        return redirect(url_for('manga'))
    book = Book.query.filter_by(title=title).first()
    if not book:
        return redirect(url_for('manga'))
    # Delegate to existing add_to_cart (pre-checkout behaviour)
    return add_to_cart(book.id)


@app.route('/update_cart/<int:book_id>', methods=['POST'])
def update_cart(book_id):
    _ensure_cart_quantity_column()
    try:
        qty = int(request.form.get('qty', 1))
    except (TypeError, ValueError):
        qty = 1

    if 'user_id' in session:
        user_id = session['user_id']
        cart_item = Cart.query.filter_by(user_id=user_id, book_id=book_id).first()
        if qty <= 0:
            if cart_item:
                db.session.delete(cart_item)
                db.session.commit()
            return redirect(url_for('cart'))
        if cart_item:
            cart_item.quantity = qty
            db.session.add(cart_item)
        else:
            db.session.add(Cart(user_id=user_id, book_id=book_id, quantity=qty))
        db.session.commit()
        return redirect(url_for('cart'))
    else:
        sess_cart = session.get('cart', [])
        updated = False
        for entry in sess_cart:
            if entry.get('book_id') == book_id:
                if qty <= 0:
                    sess_cart.remove(entry)
                else:
                    entry['qty'] = qty
                updated = True
                break
        if not updated and qty > 0:
            sess_cart.append({'book_id': book_id, 'qty': qty})
        session['cart'] = sess_cart
        return redirect(url_for('cart'))


@app.route('/remove_from_cart/<int:book_id>', methods=['POST'])
def remove_from_cart(book_id):
    _ensure_cart_quantity_column()
    if 'user_id' in session:
        user_id = session['user_id']
        Cart.query.filter_by(user_id=user_id, book_id=book_id).delete()
        db.session.commit()
        return redirect(url_for('cart'))
    else:
        sess_cart = session.get('cart', [])
        sess_cart = [e for e in sess_cart if e.get('book_id') != book_id]
        session['cart'] = sess_cart
        return redirect(url_for('cart'))


@app.route('/clear_cart', methods=['POST'])
def clear_cart():
    """Clear the current user's cart.

    - If the user is logged in: delete all Cart rows for that user.
    - Otherwise: clear the session cart list.
    """
    if 'user_id' in session:
        _ensure_cart_quantity_column()
        user_id = session['user_id']
        Cart.query.filter_by(user_id=user_id).delete()
        db.session.commit()
    else:
        session['cart'] = []
    return redirect(url_for('cart'))





# Note: session->DB cart merge removed to restore pre-checkout behavior.

# ----------- USER AUTH ----------- #

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, password):
            session['user_id'] = user.id
            flash('Logged in successfully.', 'success')
            # Respect a 'next' parameter to return the user to the page they came from.
            next_url = request.args.get('next') or request.form.get('next')
            # Basic safety: only allow relative local paths
            if next_url and next_url.startswith('/'):
                return redirect(next_url)
            return redirect(url_for('home'))
        else:
            return render_template('login.html', error="Invalid email or password")
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        hashed_pw = generate_password_hash(password)
        new_user = User(email=email, password=hashed_pw)
        db.session.add(new_user)
        db.session.commit()
        flash('Registration successful. Please sign in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')


@app.route('/logout')
def logout():
    session.pop('user_id', None)
    flash('You have been logged out.', 'info')
    return redirect(url_for('home'))

@app.route('/checkout', methods=['GET', 'POST'])
def checkout():
    # Simple checkout: show a mock checkout form (GET) and on POST
    # clear the cart and redirect back to home (Continue shopping behavior).
    if request.method == 'POST':
        # In a real app you'd persist an Order here. For now, clear the cart.
        if 'user_id' in session:
            _ensure_cart_quantity_column()
            user_id = session['user_id']
            Cart.query.filter_by(user_id=user_id).delete()
            db.session.commit()
        else:
            session['cart'] = []
        flash('Order placed (demo). Thank you! You can continue shopping.', 'success')
        return redirect(url_for('home'))

    # GET: render the checkout form
    _ensure_cart_quantity_column()
    items_data = []
    if 'user_id' in session:
        cart_items = Cart.query.filter_by(user_id=session['user_id']).all()
        for ci in cart_items:
            items_data.append({'book': ci.book, 'qty': ci.quantity or 1})
    else:
        sess_cart = session.get('cart', [])
        for entry in sess_cart:
            book = Book.query.get(entry.get('book_id'))
            if book:
                items_data.append({'book': book, 'qty': entry.get('qty', 1)})

    total = sum((it['book'].price or 0) * (it.get('qty', 1) or 1) for it in items_data)
    return render_template('checkout.html', items=items_data, total=total)


# ----------- INIT DATABASE & RUN ---------- #
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        # Ensure cart schema is up-to-date
        try:
            _ensure_cart_quantity_column()
        except Exception:
            pass

        # Seed sample books if missing
        sample_titles = {
            # Home / Featured
            "Programming Languages": (9995.00, "Home", "programming languages.jpg"),
            "General Psychology by Aparna Raghvan": (9995.00, "Home", "general pyschology.jpg"),
            "Community Health Nursing": (9995.00, "Home", "community health nursing.jpg"),
            "Principles of Marketing": (9995.00, "Home", "principles of marketing.jpg"),
            "Knowledge Management": (9995.00, "Home", "knowledge management.jpg"),
            # New Arrivals
            "The Midnight Library": (799.00, "New Arrivals", "midnight.jpg"),
            "Fourth Wing": (899.00, "New Arrivals", "fourthwing.jpeg"),
            "The Housemaid": (750.00, "New Arrivals", "housemaid.jpg"),
            "Iron Flame": (999.00, "New Arrivals", "ironflame.jpg"),
            # Manga / others
            "Naruto Vol. 1": (499.00, "Manga", "naruto.jpg"),
            "Solo Leveling": (799.00, "Manga", "solo leveling.jpg"),
            "Attack on Titan": (799.00, "Manga", "Attack_on_Titan.webp"),
            "Neon Genisis Evangelion": (799.00, "Manga", "neon genisis evangelion.jpg")
        }
        for title, (price, category, image) in sample_titles.items():
            book = Book.query.filter_by(title=title).first()
            if not book:
                db.session.add(Book(title=title, price=price, category=category, image=image))
            else:
                updated = False
                if book.category != category:
                    book.category = category
                    updated = True
                if book.price != price:
                    book.price = price
                    updated = True
                if book.image != image:
                    book.image = image
                    updated = True
                if updated:
                    db.session.add(book)
        db.session.commit()
    app.run(debug=True)
