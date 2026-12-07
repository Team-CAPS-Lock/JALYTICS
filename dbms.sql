-- Jalytics database (MySQL 8): tables in third normal form, one stored procedure and one trigger.
--
-- load_db.py runs this file and then loads the data. It can also be run by hand, in the mysql client
-- (mysql -u jalytics -p jalytics < dbms.sql) or in phpMyAdmin (database jalytics > SQL).
-- Places form a chain: a state has many districts, a district many mandals, a mandal many wells, and a well many
-- official samples. Every fact is stored once, with the place it belongs to: a state's reservoir figure in
-- scarcity_state, a district's scarcity inputs in scarcity_district, a mandal's rain in scarcity_mandal.
-- Names compare without regard to case (utf8mb4_0900_as_ci), so "NALGONDA" and "Nalgonda" are one district.
-- With binary logging on (the MySQL default), creating the trigger needs log_bin_trust_function_creators = 1,
-- set once by root: SET PERSIST log_bin_trust_function_creators = 1

-- 1. Places
CREATE TABLE IF NOT EXISTS states (
  state_id     INT AUTO_INCREMENT PRIMARY KEY,
  name         VARCHAR(120) COLLATE utf8mb4_0900_as_ci NOT NULL,
  UNIQUE KEY uq_state_name (name)
);

CREATE TABLE IF NOT EXISTS districts (
  district_id  INT AUTO_INCREMENT PRIMARY KEY,
  state_id     INT NOT NULL,
  name         VARCHAR(120) COLLATE utf8mb4_0900_as_ci NOT NULL,
  UNIQUE KEY uq_district_name (state_id, name),
  CONSTRAINT fk_district_state FOREIGN KEY (state_id) REFERENCES states (state_id)
);

CREATE TABLE IF NOT EXISTS mandals (
  mandal_id    INT AUTO_INCREMENT PRIMARY KEY,
  district_id  INT NOT NULL,
  name         VARCHAR(120) COLLATE utf8mb4_0900_as_ci NOT NULL,
  UNIQUE KEY uq_mandal_name (district_id, name),
  CONSTRAINT fk_mandal_district FOREIGN KEY (district_id) REFERENCES districts (district_id)
);

CREATE TABLE IF NOT EXISTS wells (
  well_id      INT PRIMARY KEY,                -- numbered by load_db.py
  mandal_id    INT NOT NULL,
  name         VARCHAR(160) NOT NULL,          -- CGWB station name
  latitude     DOUBLE,
  longitude    DOUBLE,
  CONSTRAINT fk_well_mandal FOREIGN KEY (mandal_id) REFERENCES mandals (mandal_id)
);

-- 2. Official CGWB samples (read-only for the website): one row per well per sampling, 18 readings
CREATE TABLE IF NOT EXISTS official_samples (
  sample_id    INT AUTO_INCREMENT PRIMARY KEY,
  well_id      INT NOT NULL,
  year         SMALLINT NOT NULL,
  ph DOUBLE, Hardness DOUBLE, Solids DOUBLE, Sulfate DOUBLE, Conductivity DOUBLE, Fluoride DOUBLE,
  Nitrate DOUBLE, Arsenic DOUBLE, Iron DOUBLE, Uranium DOUBLE, Chloride DOUBLE, Sodium DOUBLE,
  Bicarbonate DOUBLE, Calcium DOUBLE, Magnesium DOUBLE, Alkalinity DOUBLE, Carbonate DOUBLE, Silica DOUBLE,
  KEY ix_official_year (year),
  CONSTRAINT fk_official_well FOREIGN KEY (well_id) REFERENCES wells (well_id)
);

-- 3. Independent tests from the public (created, read, updated and deleted by the website)
CREATE TABLE IF NOT EXISTS samples (
  id           INT AUTO_INCREMENT PRIMARY KEY,
  mandal_id    INT NOT NULL,
  ph DOUBLE, Conductivity DOUBLE, Sodium DOUBLE, Bicarbonate DOUBLE, Carbonate DOUBLE, Alkalinity DOUBLE,
  Iron DOUBLE, Hardness DOUBLE, Solids DOUBLE, Sulfate DOUBLE, Chloride DOUBLE,
  created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_sample_mandal FOREIGN KEY (mandal_id) REFERENCES mandals (mandal_id)
);

-- Every deleted independent test is kept here by the trigger, so a delete can be undone
CREATE TABLE IF NOT EXISTS samples_deleted (
  archive_id   INT AUTO_INCREMENT PRIMARY KEY,
  id           INT NOT NULL,                   -- id the test had in samples
  mandal_id    INT NOT NULL,
  ph DOUBLE, Conductivity DOUBLE, Sodium DOUBLE, Bicarbonate DOUBLE, Carbonate DOUBLE, Alkalinity DOUBLE,
  Iron DOUBLE, Hardness DOUBLE, Solids DOUBLE, Sulfate DOUBLE, Chloride DOUBLE,
  created_at   DATETIME,                       -- when the test was added
  deleted_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_deleted_mandal FOREIGN KEY (mandal_id) REFERENCES mandals (mandal_id)
);

-- 4. Water scarcity: each input stored with the place it describes
CREATE TABLE IF NOT EXISTS scarcity_state (
  state_id                 INT PRIMARY KEY,
  region                   VARCHAR(10) NOT NULL,   -- which regional scarcity model scores its districts
  reservoir_vs_normal_pct  DOUBLE,                 -- CWC reservoir storage vs normal (NULL: no figure)
  CONSTRAINT fk_scarcity_state FOREIGN KEY (state_id) REFERENCES states (state_id)
);

CREATE TABLE IF NOT EXISTS scarcity_district (
  district_id                 INT PRIMARY KEY,
  monsoon_vs_normal_pct       DOUBLE,
  october_rain_vs_normal_mm   DOUBLE,
  october_soil                DOUBLE,
  october_soil_vs_normal_pct  DOUBLE,
  summer_soil_vs_normal_pct   DOUBLE,
  summer_heat                 DOUBLE,
  normal_year_rain            DOUBLE,
  stage_of_extraction         DOUBLE,
  stressed_units_pct          DOUBLE,
  density                     DOUBLE,
  CONSTRAINT fk_scarcity_district FOREIGN KEY (district_id) REFERENCES districts (district_id)
);

CREATE TABLE IF NOT EXISTS scarcity_mandal (
  mandal_id              INT PRIMARY KEY,
  monsoon_vs_normal_pct  DOUBLE,
  CONSTRAINT fk_scarcity_mandal FOREIGN KEY (mandal_id) REFERENCES mandals (mandal_id)
);

CREATE TABLE IF NOT EXISTS scarcity_info (
  info_id      TINYINT PRIMARY KEY,
  season       VARCHAR(40) NOT NULL,             -- the dry season the scores are for
  info         LONGTEXT NOT NULL                 -- description and test results of the scarcity model (JSON)
);

-- 5. Procedure: update one independent test, after checking the values (the API checks them too).
--    A new state, district or mandal name is added to the place tables.
DROP PROCEDURE IF EXISTS update_sample;

DELIMITER $$
CREATE PROCEDURE update_sample(
  IN p_id INT, IN p_state VARCHAR(120), IN p_district VARCHAR(120), IN p_mandal VARCHAR(120),
  IN p_ph DOUBLE, IN p_conductivity DOUBLE, IN p_sodium DOUBLE, IN p_bicarbonate DOUBLE, IN p_carbonate DOUBLE,
  IN p_alkalinity DOUBLE, IN p_iron DOUBLE, IN p_hardness DOUBLE, IN p_solids DOUBLE, IN p_sulfate DOUBLE,
  IN p_chloride DOUBLE)
BEGIN
  DECLARE v_state INT;
  DECLARE v_district INT;
  DECLARE v_mandal INT;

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

  -- The mandal of the test, adding its state, district or mandal if the name is new
  -- (COLLATE: compare the names the way the name columns do, ignoring case)
  INSERT IGNORE INTO states (name) VALUES (TRIM(p_state));
  SELECT state_id INTO v_state FROM states WHERE name = TRIM(p_state) COLLATE utf8mb4_0900_as_ci;
  INSERT IGNORE INTO districts (state_id, name) VALUES (v_state, TRIM(p_district));
  SELECT district_id INTO v_district FROM districts
   WHERE state_id = v_state AND name = TRIM(p_district) COLLATE utf8mb4_0900_as_ci;
  INSERT IGNORE INTO mandals (district_id, name) VALUES (v_district, TRIM(p_mandal));
  SELECT mandal_id INTO v_mandal FROM mandals
   WHERE district_id = v_district AND name = TRIM(p_mandal) COLLATE utf8mb4_0900_as_ci;

  UPDATE samples
     SET mandal_id = v_mandal,
         ph = p_ph, Conductivity = p_conductivity, Sodium = p_sodium, Bicarbonate = p_bicarbonate,
         Carbonate = p_carbonate, Alkalinity = p_alkalinity, Iron = p_iron, Hardness = p_hardness,
         Solids = p_solids, Sulfate = p_sulfate, Chloride = p_chloride
   WHERE id = p_id;

  -- The updated row, with its place names, returned to the caller
  SELECT s.id, st.name AS state, d.name AS district, m.name AS mandal,
         s.ph, s.Conductivity, s.Sodium, s.Bicarbonate, s.Carbonate, s.Alkalinity, s.Iron,
         s.Hardness, s.Solids, s.Sulfate, s.Chloride, s.created_at
    FROM samples s
    JOIN mandals m ON m.mandal_id = s.mandal_id
    JOIN districts d ON d.district_id = m.district_id
    JOIN states st ON st.state_id = d.state_id
   WHERE s.id = p_id;
END$$
DELIMITER ;

-- 6. Trigger: before an independent test is deleted, copy it into samples_deleted
DROP TRIGGER IF EXISTS samples_before_delete;

DELIMITER $$
CREATE TRIGGER samples_before_delete
BEFORE DELETE ON samples
FOR EACH ROW
BEGIN
  INSERT INTO samples_deleted (id, mandal_id, ph, Conductivity, Sodium, Bicarbonate, Carbonate, Alkalinity, Iron,
                               Hardness, Solids, Sulfate, Chloride, created_at)
  VALUES (OLD.id, OLD.mandal_id, OLD.ph, OLD.Conductivity, OLD.Sodium, OLD.Bicarbonate, OLD.Carbonate,
          OLD.Alkalinity, OLD.Iron, OLD.Hardness, OLD.Solids, OLD.Sulfate, OLD.Chloride, OLD.created_at);
END$$
DELIMITER ;
