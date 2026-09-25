PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE colleges (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  short_name TEXT NOT NULL UNIQUE
);

CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'student' CHECK (role IN ('student','admin')),
  college_id INTEGER REFERENCES colleges(id),
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE resources (
  id INTEGER PRIMARY KEY,
  uploader_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  description TEXT,
  resource_type TEXT NOT NULL CHECK (resource_type IN
    ('notes','ppt','previous-year-paper','lab-manual','tutorial','project-report')),
  course_code TEXT,
  subject TEXT,
  semester INTEGER CHECK (semester BETWEEN 1 AND 8),
  department TEXT,
  college_id INTEGER NOT NULL REFERENCES colleges(id),
  tags TEXT,                          -- deliberately denormalised (used only for indexing)
  file_path TEXT NOT NULL,
  original_name TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL UNIQUE,        -- exact-duplicate detection
  index_state TEXT NOT NULL DEFAULT 'queued' CHECK (index_state IN
    ('queued','processing','extracted','indexed','metadata_only','failed')),
  is_hidden INTEGER NOT NULL DEFAULT 0,
  download_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_resources_filter ON resources(college_id, semester);

CREATE TABLE bookmarks (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  resource_id INTEGER NOT NULL REFERENCES resources(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (user_id, resource_id)
);

CREATE TABLE listings (
  id INTEGER PRIMARY KEY,
  seller_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  description TEXT,
  category TEXT NOT NULL CHECK (category IN
    ('microcontroller','sensor','module','kit','tool','book','other')),
  condition TEXT NOT NULL CHECK (condition IN ('new','like_new','used')),
  listing_type TEXT NOT NULL DEFAULT 'sell' CHECK (listing_type IN ('sell','exchange','free')),
  price_inr INTEGER NOT NULL DEFAULT 0 CHECK (price_inr >= 0),
  college_id INTEGER NOT NULL REFERENCES colleges(id),
  tags TEXT,
  contact_method TEXT NOT NULL CHECK (contact_method IN ('email','phone','handle')),
  contact_value TEXT NOT NULL,
  photo_path TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','sold','removed')),
  index_state TEXT NOT NULL DEFAULT 'queued',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_listings_status_price ON listings(status, price_inr);

CREATE TABLE contact_events (
  id INTEGER PRIMARY KEY,
  listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  buyer_id INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (listing_id, buyer_id)
);

CREATE TABLE events (                 -- admin-only Events & Tech content
  id INTEGER PRIMARY KEY,
  admin_id INTEGER NOT NULL REFERENCES users(id),
  post_type TEXT NOT NULL CHECK (post_type IN
    ('hackathon','competition','workshop','seminar','opportunity','tech_update','announcement')),
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  event_date TEXT,
  link TEXT,
  tags TEXT,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','unpublished')),
  published_at TEXT,
  index_state TEXT NOT NULL DEFAULT 'queued'
);

CREATE TABLE team_posts (
  id INTEGER PRIMARY KEY,
  owner_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  description TEXT,
  post_type TEXT NOT NULL CHECK (post_type IN ('project','hackathon')),
  event_id INTEGER REFERENCES events(id),
  team_size INTEGER NOT NULL CHECK (team_size BETWEEN 2 AND 10),
  college_id INTEGER NOT NULL REFERENCES colleges(id),
  tags TEXT,
  join_by TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed','completed')),
  index_state TEXT NOT NULL DEFAULT 'queued',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_team_posts_status ON team_posts(status);

CREATE TABLE team_roles (
  id INTEGER PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES team_posts(id) ON DELETE CASCADE,
  role_name TEXT NOT NULL,
  skills TEXT,
  slots INTEGER NOT NULL CHECK (slots > 0),
  filled INTEGER NOT NULL DEFAULT 0,
  CHECK (filled >= 0 AND filled <= slots)
);

CREATE TABLE team_members (
  post_id INTEGER NOT NULL REFERENCES team_posts(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id),
  role_id INTEGER REFERENCES team_roles(id),
  joined_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (post_id, user_id)
);

CREATE TABLE join_requests (
  id INTEGER PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES team_posts(id) ON DELETE CASCADE,
  role_id INTEGER NOT NULL REFERENCES team_roles(id),
  requester_id INTEGER NOT NULL REFERENCES users(id),
  note TEXT CHECK (length(note) <= 300),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN
    ('pending','accepted','rejected','withdrawn')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  decided_at TEXT
);
CREATE UNIQUE INDEX ux_one_pending_request
  ON join_requests(post_id, requester_id) WHERE status = 'pending';

CREATE TABLE reports (
  id INTEGER PRIMARY KEY,
  reporter_id INTEGER NOT NULL REFERENCES users(id),
  target_type TEXT NOT NULL CHECK (target_type IN ('resource','listing','team_post')),
  target_id INTEGER NOT NULL,
  reason TEXT NOT NULL CHECK (reason IN
    ('inappropriate','duplicate','copyright','wrong_metadata','spam','fake','prohibited')),
  details TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','dismissed','actioned')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  resolved_by INTEGER REFERENCES users(id)
);

CREATE TABLE index_jobs (             -- durable job ledger: the "queue" survives crashes
  id INTEGER PRIMARY KEY,
  doc_type TEXT NOT NULL CHECK (doc_type IN ('R','M','P','E')),
  source_id INTEGER NOT NULL,
  op TEXT NOT NULL CHECK (op IN ('add','delete')),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN
    ('pending','processing','extracted','indexed','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  claimed_by TEXT,
  spool_path TEXT,
  error TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_jobs_status ON index_jobs(status, id);

CREATE TABLE web_cache (
  cache_key TEXT PRIMARY KEY,
  payload TEXT NOT NULL,
  fetched_at TEXT NOT NULL DEFAULT (datetime('now'))
);