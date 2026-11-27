ALTER TABLE dialogs DROP CONSTRAINT dialogs_pending_step_check;
ALTER TABLE dialogs ADD CONSTRAINT dialogs_pending_step_check
    CHECK (pending_step IS NULL OR pending_step IN ('turn', 'automatic', 'photo'));

CREATE TABLE dialog_photo_turns (
    dialog_id uuid NOT NULL REFERENCES dialogs(dialog_id) ON DELETE CASCADE,
    photo_id uuid NOT NULL,
    input_digest char(64) NOT NULL,
    image_jpeg bytea NOT NULL,
    assessment text NOT NULL CHECK (assessment IN (
        'confirm_candidate', 'dark_or_blurry', 'too_wide', 'context_missing', 'other', 'no_visible_trace'
    )),
    confirmation text CHECK (
        confirmation IS NULL OR (assessment = 'confirm_candidate' AND confirmation IN ('confirmed', 'rejected'))
    ),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (dialog_id, photo_id)
);
