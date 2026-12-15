-- M1 audit remediation (M1_REMEDIATION.md). Data written before these fixes cannot be trusted to be
-- clean, and SQLite cannot add a CHECK to an existing table, so the budget invariant is a trigger.

-- H01: an allow whose subject was redacted matches every action that redacts to the same text.
DELETE FROM permission_rules WHERE decision = 'allow' AND instr(subject, '[REDACTED]') > 0;

-- H09: attach tokens issued before tokens had a recognizable prefix cannot be redacted by shape.
-- They are revoked; the human issues new ones.
UPDATE agents SET attach_token_hash = NULL, state = 'stopped',
       state_reason = 'attach token revoked by upgrade; issue a new one'
 WHERE kind = 'attached';

-- H09, H10: events, failure reasons and human notes were stored before they were sanitized.
DELETE FROM events;
UPDATE agents SET state_reason = NULL WHERE kind = 'spawned';
UPDATE permission_requests SET reason = NULL WHERE decided_by = 'human';

-- L03: a budget is a whole number from 1 to 1000, and the credit left never leaves 0..budget.
UPDATE rooms SET auto_turn_budget = 10
 WHERE typeof(auto_turn_budget) != 'integer' OR auto_turn_budget NOT BETWEEN 1 AND 1000;
UPDATE rooms SET auto_turns_left = auto_turn_budget
 WHERE typeof(auto_turns_left) != 'integer' OR auto_turns_left NOT BETWEEN 0 AND auto_turn_budget;
CREATE TRIGGER rooms_budget_insert BEFORE INSERT ON rooms
WHEN typeof(NEW.auto_turn_budget) != 'integer' OR NEW.auto_turn_budget NOT BETWEEN 1 AND 1000
  OR typeof(NEW.auto_turns_left) != 'integer' OR NEW.auto_turns_left NOT BETWEEN 0 AND NEW.auto_turn_budget
  OR NEW.paused NOT IN (0, 1)
BEGIN SELECT RAISE(ABORT, 'invalid turn budget'); END;
CREATE TRIGGER rooms_budget_update BEFORE UPDATE ON rooms
WHEN typeof(NEW.auto_turn_budget) != 'integer' OR NEW.auto_turn_budget NOT BETWEEN 1 AND 1000
  OR typeof(NEW.auto_turns_left) != 'integer' OR NEW.auto_turns_left NOT BETWEEN 0 AND NEW.auto_turn_budget
  OR NEW.paused NOT IN (0, 1)
BEGIN SELECT RAISE(ABORT, 'invalid turn budget'); END;
