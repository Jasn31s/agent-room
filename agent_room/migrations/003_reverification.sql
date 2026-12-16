-- M1 re-verification (M1_REMEDIATION_2.md). Rows an earlier version stored are brought to the rules that now
-- hold at the write boundary. What cannot be made exact is retired, so that the human decides again.
-- scrub(), clean_json(), clean_subject(), rule_subject(), rule_reading(), expanduser() and absolute() are the
-- hub's own functions (hub.py, _upgrade_functions).

-- R03: a launch reserves its account until its exit is confirmed, and the reservation outlives the hub.
-- An agent that an earlier hub left active was never confirmed stopped. Nor can a `refused` one be told from
-- one whose stop had failed, so the human confirms those once.
ALTER TABLE agents ADD COLUMN exit_confirmed INTEGER NOT NULL DEFAULT 1 CHECK (exit_confirmed IN (0, 1));
UPDATE agents SET exit_confirmed = 0
 WHERE kind = 'spawned' AND state IN ('starting', 'idle', 'running', 'stopping', 'refused');

-- R04, R05: events were stored before usage labels and the places a summary may come from were restricted.
DELETE FROM events;

-- R04, R15: text that was stored before it was scrubbed where it is written.
UPDATE agents SET state_reason = scrub(state_reason) WHERE state_reason IS NOT NULL;
UPDATE agents SET provider_session_id = NULL WHERE scrub(provider_session_id) != provider_session_id;
UPDATE messages SET body = scrub(body) WHERE kind != 'reasoning' AND scrub(body) != body;
UPDATE messages SET body = clean_json(body) WHERE kind = 'reasoning';  -- `null` if it is no longer JSON
-- The old scrubber cut across a record's fields: what is left may not be JSON, or be JSON with fewer fields.
-- Such a record is retired. `IS`, because a field that is missing has no type.
DELETE FROM messages
 WHERE kind = 'reasoning' AND NOT (json_type(body) IS 'object' AND (source IS NOT 'self' OR (
       json_type(body, '$.claim') IS 'text' AND json_type(body, '$.why') IS 'text'
       AND json_type(body, '$.evidence') IS 'array' AND json_type(body, '$.assumptions') IS 'array')));
-- A subject may be the JSON of a tool's input, so it is cleaned by key as well, like the input beside it.
UPDATE permission_requests
   SET tool = scrub(tool), subject = clean_subject(subject), reason = scrub(reason), input_json = clean_json(input_json);
UPDATE rooms SET project_path = scrub(project_path) WHERE scrub(project_path) != project_path;
-- A name that reads like a key is replaced, by one with an underscore, which no name given through the hub can
-- have, so the replacement is never taken. A profile whose stored path had to be changed no longer says
-- where it pointed, so it stops being the authorized account until the human locks it again.
UPDATE rooms SET name = 'room_' || id WHERE scrub(name) != name;
UPDATE agents SET name = 'agent_' || id WHERE scrub(name) != name;
DELETE FROM provider_locks WHERE profile_id IN
  (SELECT id FROM profiles WHERE scrub(config_dir) != config_dir OR scrub(binary_path) != binary_path);
UPDATE profiles SET name = 'profile_' || id WHERE scrub(name) != name;
UPDATE profiles SET config_dir = scrub(config_dir), binary_path = scrub(binary_path)
 WHERE scrub(config_dir) != config_dir OR scrub(binary_path) != binary_path;

-- R11: a profile directory is compared as text and handed to the CLI, so it is stored absolute. `~` has one
-- meaning. A relative path has none that the hub can know, nor has `~name` for a user that does not exist:
-- it is resolved under the hub's home, and the profile stops being the authorized account until the human
-- confirms it by locking it again.
DELETE FROM provider_locks WHERE profile_id IN
  (SELECT id FROM profiles WHERE config_dir != '' AND substr(expanduser(config_dir), 1, 1) != '/');
UPDATE profiles SET config_dir = absolute(config_dir) WHERE config_dir != '' AND substr(config_dir, 1, 1) != '/';

-- R15: a rule whose subject held a credential is cleaned here; one whose tool reads like a credential names no
-- action and is removed with the unreadable rules below. Earlier versions also stored whatever they were given
-- as a rule's scope: a rule for a room or an agent that does not exist applies to nothing, and is removed.
UPDATE permission_rules SET scope_id = NULL WHERE scope = 'global';
DELETE FROM permission_rules
 WHERE scope != 'global' AND NOT (typeof(scope_id) = 'integer' AND (
       (scope = 'room' AND scope_id IN (SELECT id FROM rooms)) OR (scope = 'agent' AND scope_id IN (SELECT id FROM agents))));
UPDATE permission_rules SET subject = clean_subject(subject);

-- R08, R09, R13: rules are rewritten in the one form requests are now compared in. For a tool whose subject is
-- one field of its input (a command line, a path, a URL, a query), a stored subject that is JSON can be read two
-- ways: as that text itself, or as the whole input, which is how schema 1 stored some tools and schema 2 stored a
-- command with options. An allow that can be read two ways is retired. A deny is kept in both readings. A rule
-- that can no longer name an action (an unknown tool, an incomplete MCP name, input that is not JSON) is removed.
CREATE TEMP TABLE rule_readings AS
SELECT id, rule_subject(tool, subject) AS as_text, rule_reading(tool, subject) AS as_input FROM permission_rules;
DELETE FROM permission_rules
 WHERE id IN (SELECT id FROM rule_readings WHERE as_text IS NULL AND as_input IS NULL);
DELETE FROM permission_rules
 WHERE decision = 'allow' AND id IN (SELECT id FROM rule_readings WHERE as_input IS NOT NULL);
UPDATE permission_rules
   SET subject = (SELECT COALESCE(as_text, as_input) FROM rule_readings r WHERE r.id = permission_rules.id);
-- Redacted, an allow no longer names one action.
DELETE FROM permission_rules WHERE decision = 'allow' AND instr(subject, '[REDACTED]') > 0;
-- Rules were never deleted before, and SQLite hands the highest id out again. A decision on record must not
-- come to point at whichever rule takes the id of the one that made it.
UPDATE permission_requests SET decided_by = decided_by || ' (retired)'
 WHERE decided_by LIKE 'rule:%' AND CAST(substr(decided_by, 6) AS INTEGER) NOT IN (SELECT id FROM permission_rules);
-- Last, because a new row may take the id of one that was just deleted.
INSERT INTO permission_rules(scope, scope_id, tool, subject, decision, created_at)
SELECT p.scope, p.scope_id, p.tool, r.as_input, p.decision, p.created_at
  FROM permission_rules p JOIN rule_readings r ON r.id = p.id
 WHERE r.as_input IS NOT NULL AND r.as_text IS NOT NULL AND r.as_input != r.as_text;
DROP TABLE rule_readings;

-- R07: a paused room has no credit left, so a credit that comes back ends the pause. Enforced here too.
UPDATE rooms SET auto_turns_left = 0 WHERE paused = 1 AND auto_turns_left > 0;  -- it stays paused until the human continues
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
