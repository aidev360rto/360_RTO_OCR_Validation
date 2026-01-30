
CREATE TABLE credit_wallet (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    client_id UUID UNIQUE NOT NULL,
    total_credits INT NOT NULL DEFAULT 0,
    used_credits INT NOT NULL DEFAULT 0,
    available_credits INT NOT NULL DEFAULT 0,
    expires_at TIMESTAMP NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);


CREATE TABLE credit_ledger (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    client_id UUID NOT NULL,
    reference_id UUID NULL,
    entry_type VARCHAR(10) CHECK (entry_type IN ('CREDIT', 'DEBIT')),
    amount INT NOT NULL,
    reason VARCHAR(30) CHECK (
        reason IN ('PURCHASE', 'ATV_VALIDATION', 'REFUND')
    ),
    balance_after INT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);


CREATE TABLE credit_packages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(50) UNIQUE NOT NULL,
    credits INT NOT NULL,
    price NUMERIC(10,2),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);


CREATE TABLE validation_jobs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    client_id UUID NOT NULL,
    document_id UUID NOT NULL,
    status VARCHAR(20) CHECK (
        status IN ('PENDING', 'PROCESSING', 'SUCCESS', 'FAILED')
    ),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP NULL
);
