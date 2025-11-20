import sqlite3
import os
p = 'bookstore.db'
# prefer instance DB if present
if (not os.path.exists(p) or (os.path.exists(p) and os.path.getsize(p)==0)) and os.path.exists(os.path.join('instance','bookstore.db')):
    p = os.path.join('instance','bookstore.db')
print('DB path used:', p, 'exists:', os.path.exists(p), 'size:', os.path.getsize(p) if os.path.exists(p) else 'n/a')
conn = sqlite3.connect(p)
cur = conn.cursor()
cur.execute("PRAGMA table_info('user')")
rows = cur.fetchall()
print('columns:', rows)
if any(r[1]=='avatar' for r in rows):
    print('avatar column present')
else:
    print('avatar missing; adding')
    try:
        cur.execute("ALTER TABLE user ADD COLUMN avatar TEXT")
        conn.commit()
        print('added avatar column')
    except Exception as e:
        print('failed to add avatar column:', e)
    cur.execute("PRAGMA table_info('user')")
    print('after:', cur.fetchall())
conn.close()
