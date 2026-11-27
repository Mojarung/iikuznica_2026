ALTER TABLE dialog_photo_turns
    ADD COLUMN observation jsonb NOT NULL DEFAULT '{}';
