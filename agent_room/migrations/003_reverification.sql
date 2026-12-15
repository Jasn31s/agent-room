-- M1 re-verification (M1_REMEDIATION_2.md). Rows an earlier version stored are brought to the rules that now
-- hold at the write boundary. What cannot be made exact is retired, so that the human decides again.
-- scrub(), clean_json(), rule_subject() and absolute() are the hub's own functions (hub.py, _upgrade_functions).

-- R03: a launch reserves its account until its exit is confirmed, and the reservation outlives the hub.
-- An agent that an earlier hub left active was never confirmed stopped.
ALTER TABLE agents ADD COLUMN exit_confirmed INTEGER NOT NULL DEFAULT 1 CHECK (exit_confirmed IN (0, 1));
UPDATE agents SET exit_confirmed = 0
 WHERE kind = 'spawned' AND state IN ('starting', 'idle', 'running', 'stopping');

-- R04, R05: events were stored before usage labels and the places a summary may come from were restricted.
DELETE FROM events;

-- R04, R15: text that was stored before it was scrubbed where it is written.
UPDATE agents SET state_reason = scrub(state_reason) WHERE state_reason IS NOT NULL;
UPDATE agents SET provider_session_id = NULL WHERE scrub(provider_session_id) != provider_session_id;
UPDATE messages SET body = scrub(body) WHERE kind != 'reasoning' AND scrub(body) != body;
UPDATE messages SET body = clean_json(body) WHERE kind = 'reasoning' AND json_valid(body);
UPDATE permission_requests
   SET tool = scrub(tool), subject = scrub(subject), reason = scrub(reason), input_json = clean_json(input_json);
UPDATE rooms SET project_path = scrub(project_path) WHERE scrub(project_path) != project_path;
-- A name that reads like a key is replaced. A profile whose stored path had to be changed no longer says
-- where it pointed, so it stops being the authorized account until the human locks it again.
UPDATE rooms SET name = 'room-' || id WHERE scrub(name) != name;
UPDATE agents SET name = 'agent-' || id WHERE scrub(name) != name;
DELETE FROM provider_locks WHERE profile_id IN
  (SELECT id FROM profiles WHERE scrub(config_dir) != config_dir OR scrub(binary_path) != binary_path);
UPDATE profiles SET name = 'profile-' || id WHERE scrub(name) != name;
UPDATE profiles SET config_dir = scrub(config_dir), binary_path = scrub(binary_path)
 WHERE scrub(config_dir) != config_dir OR scrub(binary_path) != binary_path;

-- R11: a profile directory is compared as text and handed to the CLI, so it is stored absolute. `~` has one
-- meaning. A relative path has none that the hub can know: it is resolved under the hub's home, and the
-- profile stops being the authorized account until the human confirms it by locking it again.
DELETE FROM provider_locks WHERE profile_id IN
  (SELECT id FROM profiles WHERE config_dir != '' AND substr(config_dir, 1, 1) NOT IN ('/', '~'));
UPDATE profiles SET config_dir = absolute(config_dir) WHERE config_dir != '' AND substr(config_dir, 1, 1) != '/';

-- R15: a rule whose tool or subject held a credential. Redacted, an allow no longer names one action.
DELETE FROM permission_rules WHERE scrub(tool) != tool;
UPDATE permission_rules SET subject = scrub(subject) WHERE scrub(subject) != subject;
DELETE FROM permission_rules WHERE decision = 'allow' AND instr(subject, '[REDACTED]') > 0;

-- R08: a command's identity is now always the same typed form. Before, it was the bare command line, or
-- JSON when the command had options, so a stored subject that starts with '{' can be read both ways.
-- Such an allow is retired. Such a deny is kept in both readings.
DELETE FROM permission_rules
 WHERE tool IN ('Bash', 'commandExecution') AND decision = 'allow' AND substr(subject, 1, 1) = '{';
INSERT INTO permission_rules(scope, scope_id, tool, subject, decision, created_at)
SELECT scope, scope_id, tool, rule_subject(tool, subject), decision, created_at FROM permission_rules
 WHERE tool IN ('Bash', 'commandExecution') AND substr(subject, 1, 1) = '{'
   AND rule_subject(tool, subject) IS NOT NULL;
-- R08, R09, R13: every other rule is rewritten in the form requests are compared in. One that can no longer
-- name an action (an unknown tool, an incomplete MCP name, input that is not JSON) is removed.
DELETE FROM permission_rules
 WHERE NOT (tool IN ('Bash', 'commandExecution') AND substr(subject, 1, 1) = '{')
   AND rule_subject(tool, subject) IS NULL;
UPDATE permission_rules SET subject = rule_subject(tool, subject)
 WHERE NOT (tool IN ('Bash', 'commandExecution') AND substr(subject, 1, 1) = '{');

-- R07: a paused room has no credit left, so a credit that comes back ends the pause. Enforced here too.
UPDATE rooms SET paused = 0 WHERE paused = 1 AND auto_turns_left > 0;
DROP TRIGGER rooms_budget_insert;
DROP TRIGGER rooms_budget_update;
CREATE TRIGGER rooms_budget_insert BEFORE INSERT ON rooms
WHEN typeof(NEW.auto_turn_budget) != 'integer' OR NEW.auto_turn_budget NOT BETWEEN 1 AND 1000
  OR typeof(NEW.auto_turns_left) != 'integer' OR NEW.auto_turns_left NOT BETWEEN 0 AND NEW.auto_turn_budget
  OR NEW.paused NOT IN (0, 1) OR (NEW.paused = 1 AND NEW.auto_turns_left > 0)
BEGIN SELECT RAISE(ABORT, 'invalid turn budget'); END;
CREATE TRIGGER rooms_budget_update BEFORE UPDATE ON rooms
WHEN typeof(NEW.auto_turn_budget) != 'integer' OR NEW.auto_turn_budget NOT BETWEEN 1 AND 1000
  OR typeof(NEW.auto_turns_left) != 'integer' OR NEW.auto_turns_left NOT BETWEEN 0 AND NEW.auto_turn_budget
  OR NEW.paused NOT IN (0, 1) OR (NEW.paused = 1 AND NEW.auto_turns_left > 0)
BEGIN SELECT RAISE(ABORT, 'invalid turn budget'); END;
