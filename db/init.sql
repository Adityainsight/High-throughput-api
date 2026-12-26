CREATE TABLE items(id int PRIMARY KEY, name text NOT NULL, price int NOT NULL);
CREATE TABLE events(event_id uuid PRIMARY KEY, item_id int NOT NULL, kind text NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT now());
INSERT INTO items SELECT g, 'item-' || g, (g * 7) % 1000 FROM generate_series(1, 10000) g;
