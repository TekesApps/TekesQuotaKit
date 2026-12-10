CREATE TABLE tq_admin_oidc_flows (
	id BIGINT NOT NULL AUTO_INCREMENT,
	state_hash VARCHAR(64) NOT NULL,
	browser_hash VARCHAR(64) NOT NULL,
	verifier VARCHAR(96) NOT NULL,
	nonce VARCHAR(64) NOT NULL,
	expires_at DATETIME(6) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (state_hash)
);

CREATE INDEX ix_tq_admin_oidc_flows_expires_at ON tq_admin_oidc_flows (expires_at);

CREATE TABLE tq_admin_oidc_logout_events (
	id BIGINT NOT NULL AUTO_INCREMENT,
	event_key VARCHAR(64) NOT NULL,
	expires_at DATETIME(6) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (event_key)
);

CREATE INDEX ix_tq_admin_oidc_logout_events_expires_at ON tq_admin_oidc_logout_events (expires_at);

CREATE TABLE tq_admin_oidc_bindings (
	id BIGINT NOT NULL AUTO_INCREMENT,
	admin_user_id BIGINT NOT NULL,
	identity_key VARCHAR(64) NOT NULL,
	issuer VARCHAR(512) NOT NULL,
	subject VARCHAR(255) NOT NULL,
	activated BOOL NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(admin_user_id) REFERENCES tq_admin_users (id),
	UNIQUE (admin_user_id),
	UNIQUE (identity_key)
);

CREATE TABLE tq_admin_oidc_sessions (
	id BIGINT NOT NULL AUTO_INCREMENT,
	session_id BIGINT NOT NULL,
	sid_key VARCHAR(64),
	PRIMARY KEY (id),
	FOREIGN KEY(session_id) REFERENCES tq_admin_sessions (id),
	UNIQUE (session_id)
);

CREATE INDEX ix_tq_admin_oidc_sessions_sid_key ON tq_admin_oidc_sessions (sid_key);
