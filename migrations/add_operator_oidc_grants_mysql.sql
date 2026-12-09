CREATE TABLE tq_admin_oidc_grants (
    id BIGINT NOT NULL PRIMARY KEY AUTO_INCREMENT,
    binding_id BIGINT NOT NULL UNIQUE,
    policy VARCHAR(64) NOT NULL,
    role VARCHAR(32),
    FOREIGN KEY (binding_id) REFERENCES tq_admin_oidc_bindings (id) ON DELETE CASCADE
);
