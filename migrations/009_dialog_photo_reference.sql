ALTER TABLE dialog_photo_turns DROP CONSTRAINT dialog_photo_turns_assessment_check;
ALTER TABLE dialog_photo_turns ADD CONSTRAINT dialog_photo_turns_assessment_check CHECK (assessment IN (
    'confirm_candidate', 'dark_or_blurry', 'too_wide', 'context_missing', 'other', 'no_visible_trace', 'reference_photo'
));
