-- Jalytics: stored procedure and trigger for the table of independent tests (samples).
--
-- main.py runs this file on every start, so the database always has the current versions.
-- It can also be run by hand, in the mysql client (mysql -u jalytics -p jalytics < dbms.sql)
-- or in phpMyAdmin (database jalytics > SQL).
-- With binary logging on (the MySQL default), creating a trigger needs log_bin_trust_function_creators = 1,
-- set once by root: SET PERSIST log_bin_trust_function_creators = 1

-- 1. Table: every deleted independent test is kept here by the trigger, so a delete can be undone
CREATE TABLE IF NOT EXISTS samples_deleted (
  archive_id   INT AUTO_INCREMENT PRIMARY KEY,
  id           INT NOT NULL,              -- id the test had in samples
  state        VARCHAR(120) NOT NULL,
  district     VARCHAR(120) NOT NULL,
  mandal       VARCHAR(120) NOT NULL,
  ph           DOUBLE, Conductivity DOUBLE, Sodium DOUBLE, Bicarbonate DOUBLE, Carbonate DOUBLE,
  Alkalinity   DOUBLE, Iron DOUBLE, Hardness DOUBLE, Solids DOUBLE, Sulfate DOUBLE, Chloride DOUBLE,
  created_at   DATETIME,                  -- when the test was added
  deleted_at   DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 2. Procedure: update one independent test, after checking the values (the API checks them too)
DROP PROCEDURE IF EXISTS update_sample;

DELIMITER $$
CREATE PROCEDURE update_sample(
  IN p_id INT, IN p_state VARCHAR(120), IN p_district VARCHAR(120), IN p_mandal VARCHAR(120),
  IN p_ph DOUBLE, IN p_conductivity DOUBLE, IN p_sodium DOUBLE, IN p_bicarbonate DOUBLE, IN p_carbonate DOUBLE,
  IN p_alkalinity DOUBLE, IN p_iron DOUBLE, IN p_hardness DOUBLE, IN p_solids DOUBLE, IN p_sulfate DOUBLE,
  IN p_chloride DOUBLE)
BEGIN
  IF NOT EXISTS (SELECT 1 FROM samples WHERE id = p_id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'No independent test with this id';
  END IF;
  IF TRIM(IFNULL(p_state, '')) = '' OR TRIM(IFNULL(p_district, '')) = '' OR TRIM(IFNULL(p_mandal, '')) = '' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'State, district and mandal are required';
  END IF;
  IF p_ph < 0 OR p_ph > 14 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'pH must be between 0 and 14';
  END IF;
  -- A missing reading (NULL) is allowed; a reading that is there must not be negative
  IF LEAST(IFNULL(p_conductivity, 0), IFNULL(p_sodium, 0), IFNULL(p_bicarbonate, 0), IFNULL(p_carbonate, 0),
           IFNULL(p_alkalinity, 0), IFNULL(p_iron, 0), IFNULL(p_hardness, 0), IFNULL(p_solids, 0),
           IFNULL(p_sulfate, 0), IFNULL(p_chloride, 0)) < 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Readings must be 0 or more';
  END IF;

  UPDATE samples
     SET state = TRIM(p_state), district = TRIM(p_district), mandal = TRIM(p_mandal),
         ph = p_ph, Conductivity = p_conductivity, Sodium = p_sodium, Bicarbonate = p_bicarbonate,
         Carbonate = p_carbonate, Alkalinity = p_alkalinity, Iron = p_iron, Hardness = p_hardness,
         Solids = p_solids, Sulfate = p_sulfate, Chloride = p_chloride
   WHERE id = p_id;

  SELECT * FROM samples WHERE id = p_id;   -- the updated row, returned to the caller
END$$
DELIMITER ;

-- 3. Trigger: before an independent test is deleted, copy it into samples_deleted
DROP TRIGGER IF EXISTS samples_before_delete;

DELIMITER $$
CREATE TRIGGER samples_before_delete
BEFORE DELETE ON samples
FOR EACH ROW
BEGIN
  INSERT INTO samples_deleted (id, state, district, mandal, ph, Conductivity, Sodium, Bicarbonate, Carbonate,
                               Alkalinity, Iron, Hardness, Solids, Sulfate, Chloride, created_at)
  VALUES (OLD.id, OLD.state, OLD.district, OLD.mandal, OLD.ph, OLD.Conductivity, OLD.Sodium, OLD.Bicarbonate,
          OLD.Carbonate, OLD.Alkalinity, OLD.Iron, OLD.Hardness, OLD.Solids, OLD.Sulfate, OLD.Chloride,
          OLD.created_at);
END$$
DELIMITER ;
