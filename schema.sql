CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('student', 'admin'))
);

CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY,
    catalog TEXT NOT NULL,
    timetable TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES users(id),
    dataset_id INTEGER NOT NULL REFERENCES datasets(id),
    data TEXT NOT NULL,
    confirmed INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0, 1)),
    UNIQUE (student_id, id)
);

CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES users(id),
    plan_id INTEGER NOT NULL,
    data TEXT NOT NULL,
    FOREIGN KEY (student_id, plan_id) REFERENCES plans(student_id, id)
);

-- Courses missing from the catalog whose prerequisites the student says are done.
CREATE TABLE IF NOT EXISTS confirmed_prerequisites (
    student_id INTEGER NOT NULL,
    plan_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    PRIMARY KEY (student_id, plan_id, code),
    FOREIGN KEY (student_id, plan_id) REFERENCES plans(student_id, id)
);

-- Kept separate so authentication never loads redaction data.
CREATE TABLE IF NOT EXISTS student_identity (
    student_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    full_name TEXT NOT NULL,
    university_number TEXT NOT NULL
);

-- Saved ChatGPT replies: the same request gives the same answer, and the exact JSON sent can be inspected.
-- Never linked to a student.
CREATE TABLE IF NOT EXISTS ai_replies (
    id TEXT PRIMARY KEY,
    sent TEXT NOT NULL,
    reply TEXT NOT NULL
);
