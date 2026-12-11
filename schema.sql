PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('photographer', 'business', 'admin')),
    email_verified_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS app_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS email_challenges (
    id INTEGER PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    email TEXT NOT NULL COLLATE NOCASE,
    purpose TEXT NOT NULL CHECK (purpose IN ('verify_email', 'reset_password')),
    code_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    attempts_remaining INTEGER NOT NULL DEFAULT 5 CHECK (attempts_remaining BETWEEN 0 AND 5),
    used_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS photographer_profiles (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    bio TEXT NOT NULL DEFAULT '',
    full_name TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    specialties TEXT NOT NULL DEFAULT '',
    experience TEXT NOT NULL DEFAULT '',
    profile_image TEXT NOT NULL DEFAULT '',
    skill_level TEXT CHECK (skill_level IS NULL OR skill_level IN ('beginner', 'intermediate', 'advanced')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS business_profiles (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    business_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS portfolio_items (
    id INTEGER PRIMARY KEY,
    photographer_id INTEGER NOT NULL REFERENCES photographer_profiles(id) ON DELETE CASCADE,
    image_url TEXT NOT NULL,
    caption TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS assessments (
    id INTEGER PRIMARY KEY,
    photographer_id INTEGER NOT NULL REFERENCES photographer_profiles(id) ON DELETE CASCADE,
    reviewer_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    practical_task_result TEXT,
    portfolio_review_result TEXT,
    mentor_interview_result TEXT,
    skill_score REAL CHECK (skill_score IS NULL OR skill_score BETWEEN 1 AND 5),
    recommended_skill_level TEXT CHECK (recommended_skill_level IS NULL OR recommended_skill_level IN ('beginner', 'intermediate', 'advanced')),
    notes TEXT NOT NULL DEFAULT '',
    assessed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    business_id INTEGER NOT NULL REFERENCES business_profiles(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    opportunity_type TEXT NOT NULL DEFAULT 'project' CHECK (opportunity_type IN ('internship', 'volunteer', 'project')),
    description TEXT NOT NULL DEFAULT '',
    deliverables TEXT NOT NULL DEFAULT '',
    instructions TEXT NOT NULL DEFAULT '',
    shoot_type TEXT NOT NULL,
    location TEXT NOT NULL,
    deadline TEXT,
    budget_amount REAL CHECK (budget_amount IS NULL OR budget_amount >= 0),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_progress', 'completed', 'cancelled')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    photographer_id INTEGER NOT NULL REFERENCES photographer_profiles(id) ON DELETE RESTRICT,
    message TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected', 'withdrawn')),
    agreed_amount REAL CHECK (agreed_amount IS NULL OR agreed_amount >= 0),
    payment_status TEXT NOT NULL DEFAULT 'unpaid' CHECK (payment_status IN ('unpaid', 'paid')),
    paid_date TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (project_id, photographer_id),
    CHECK ((payment_status = 'paid' AND paid_date IS NOT NULL) OR (payment_status = 'unpaid' AND paid_date IS NULL))
);

CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    rater_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    rated_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    skill_score INTEGER NOT NULL CHECK (skill_score BETWEEN 1 AND 5),
    performance_score INTEGER NOT NULL CHECK (performance_score BETWEEN 1 AND 5),
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (rater_id <> rated_user_id),
    UNIQUE (project_id, rater_id, rated_user_id)
);

-- Project delivery and separate post-project reviews. Skill is assessed by
-- mentors; project reviews record performance and two-way client feedback.
CREATE TABLE IF NOT EXISTS project_submissions (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL UNIQUE REFERENCES projects(id) ON DELETE CASCADE,
    photographer_id INTEGER NOT NULL REFERENCES photographer_profiles(id) ON DELETE RESTRICT,
    submission_note TEXT NOT NULL DEFAULT '',
    submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS submission_items (
    id INTEGER PRIMARY KEY,
    submission_id INTEGER NOT NULL REFERENCES project_submissions(id) ON DELETE CASCADE,
    image_url TEXT NOT NULL,
    caption TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS project_reviews (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    reviewer_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    reviewee_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    performance_score INTEGER NOT NULL CHECK (performance_score BETWEEN 1 AND 5),
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (reviewer_id <> reviewee_id),
    UNIQUE (project_id, reviewer_id, reviewee_id)
);

-- Ratings can only be exchanged by the business and accepted photographer
-- on a completed project. Either participant may be the rater.
CREATE TRIGGER IF NOT EXISTS validate_rating_participants_insert
BEFORE INSERT ON ratings
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1
        FROM projects AS p
        JOIN business_profiles AS b ON b.id = p.business_id
        JOIN applications AS a ON a.project_id = p.id AND a.status = 'accepted'
        JOIN photographer_profiles AS ph ON ph.id = a.photographer_id
        WHERE p.id = NEW.project_id
          AND p.status = 'completed'
          AND (
              (NEW.rater_id = b.user_id AND NEW.rated_user_id = ph.user_id)
              OR (NEW.rater_id = ph.user_id AND NEW.rated_user_id = b.user_id)
          )
    ) THEN RAISE(ABORT, 'rating participants must be the business and accepted photographer on a completed project') END;
END;

CREATE TRIGGER IF NOT EXISTS validate_rating_participants_update
BEFORE UPDATE OF project_id, rater_id, rated_user_id ON ratings
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1
        FROM projects AS p
        JOIN business_profiles AS b ON b.id = p.business_id
        JOIN applications AS a ON a.project_id = p.id AND a.status = 'accepted'
        JOIN photographer_profiles AS ph ON ph.id = a.photographer_id
        WHERE p.id = NEW.project_id
          AND p.status = 'completed'
          AND (
              (NEW.rater_id = b.user_id AND NEW.rated_user_id = ph.user_id)
              OR (NEW.rater_id = ph.user_id AND NEW.rated_user_id = b.user_id)
          )
    ) THEN RAISE(ABORT, 'rating participants must be the business and accepted photographer on a completed project') END;
END;

CREATE INDEX IF NOT EXISTS idx_portfolio_photographer ON portfolio_items(photographer_id);
CREATE INDEX IF NOT EXISTS idx_assessments_photographer ON assessments(photographer_id);
CREATE INDEX IF NOT EXISTS idx_projects_business_status ON projects(business_id, status);
CREATE INDEX IF NOT EXISTS idx_applications_project_status ON applications(project_id, status);
CREATE INDEX IF NOT EXISTS idx_ratings_rated_user ON ratings(rated_user_id);
CREATE INDEX IF NOT EXISTS idx_email_challenges_email_purpose ON email_challenges(email, purpose, created_at);
