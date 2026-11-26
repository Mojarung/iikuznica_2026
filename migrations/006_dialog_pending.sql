ALTER TABLE dialogs ADD COLUMN pending_step text
    CHECK (pending_step IS NULL OR pending_step IN ('turn', 'automatic'));
