CREATE TABLE tq_admin_oidc_grants (
    id INTEGER NOT NULL PRIMARY KEY,
    binding_id INTEGER NOT NULL UNIQUE,
    policy VARCHAR(64) NOT NULL,
    role VARCHAR(32),
    FOREIGN KEY (binding_id) REFERENCES tq_admin_oidc_bindings (id) ON DELETE CASCADE
);
