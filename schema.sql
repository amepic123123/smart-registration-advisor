CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('student', 'admin', 'advisor'))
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

CREATE UNIQUE INDEX IF NOT EXISTS schedules_owner ON schedules (student_id, id);

-- Union advisor review requests (Article 18): created only when a student explicitly shares a schedule.
-- Never holds student name, university number, grades, or GPA.
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES users(id),
    schedule_id INTEGER NOT NULL,
    hours INTEGER NOT NULL,
    overload INTEGER NOT NULL DEFAULT 0 CHECK (overload IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    note TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (student_id, schedule_id) REFERENCES schedules(student_id, id) ON DELETE CASCADE,
    UNIQUE (student_id, schedule_id)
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
