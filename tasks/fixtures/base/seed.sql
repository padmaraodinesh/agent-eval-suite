INSERT INTO expenses (id, date, category, amount_cents, note) VALUES
  (1,  '2026-01-03', 'rent',      120000, 'january rent'),
  (2,  '2026-01-05', 'food',        4520, 'groceries'),
  (3,  '2026-01-09', 'transport',   1850, 'metro card'),
  (4,  '2026-01-12', 'fun',         3200, 'cinema'),
  (5,  '2026-01-14', 'food',        2275, 'bakery'),
  (6,  '2026-01-20', 'misc',        1640, 'uber to airport'),
  (7,  '2026-01-27', 'food',        6110, 'groceries'),
  (8,  '2026-02-02', 'rent',      120000, 'february rent'),
  (9,  '2026-02-03', 'food',         480, 'coffee'),
  (10, '2026-02-07', 'fun',         8900, 'concert tickets'),
  (11, '2026-02-11', 'food',        5230, 'groceries'),
  (12, '2026-02-15', 'misc',        2210, 'uber home'),
  (13, '2026-02-19', 'transport',   1850, 'metro card'),
  (14, '2026-02-24', 'food',        3995, 'restaurant'),
  (15, '2026-02-26', 'fun',         4500, 'board games'),
  (16, '2026-03-02', 'rent',      120000, 'march rent'),
  (17, '2026-03-04', 'food',        4875, 'groceries'),
  (18, '2026-03-08', 'misc',         990, 'phone case'),
  (19, '2026-03-10', 'transport',   1850, 'metro card'),
  (20, '2026-03-15', 'fun',         2600, 'museum'),
  (21, '2026-03-18', 'misc',        1475, 'uber downtown'),
  (22, '2026-03-22', 'food',        5610, 'groceries');

INSERT INTO budgets (category, limit_cents) VALUES
  ('rent', 120000), ('food', 15000), ('transport', 5000), ('fun', 10000), ('misc', 4000);

INSERT INTO todos (id, title, due, done) VALUES
  (1, 'file taxes',     '2026-04-15', 0),
  (2, 'renew passport', '2026-05-01', 0),
  (3, 'cancel gym',     NULL,         1),
  (4, 'call landlord',  NULL,         1),
  (5, 'book dentist',   '2026-03-30', 0);
