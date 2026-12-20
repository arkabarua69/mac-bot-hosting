SET NAMES utf8mb4;
CREATE TABLE users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  email VARCHAR(255) NOT NULL UNIQUE,
  username VARCHAR(40) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  role ENUM('admin','user') NOT NULL DEFAULT 'user',
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  email_verified TINYINT(1) NOT NULL DEFAULT 0,
  plan_id INT NULL,
  billing_started_at VARCHAR(32) NULL,
  billing_expires_at VARCHAR(32) NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE plans (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(60) NOT NULL,
  price_monthly DECIMAL(8,2) NOT NULL DEFAULT 0,
  bot_slots INT NOT NULL DEFAULT 1,
  cpu_limit DECIMAL(4,2) NOT NULL DEFAULT 0.5,   -- CPU cores per bot
  ram_mb INT NOT NULL DEFAULT 256,
  storage_mb INT NOT NULL DEFAULT 512,
  pids_limit INT NOT NULL DEFAULT 128,
  features JSON NULL,
  is_active TINYINT(1) DEFAULT 1,
  sort_order INT DEFAULT 0
);
CREATE TABLE user_limits (               -- admin per-user overrides of plan
  user_id INT PRIMARY KEY, bot_slots INT, cpu_limit DECIMAL(4,2), ram_mb INT,
  storage_mb INT, pids_limit INT,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE bots (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  name VARCHAR(60) NOT NULL,
  runtime ENUM('python','node') NOT NULL,
  library ENUM('discord.py','pycord','nextcord','discord.js') NOT NULL,
  start_command VARCHAR(255) NOT NULL,
  token_encrypted TEXT NULL,             -- Fernet-encrypted, injected as env var only
  container_id VARCHAR(80) NULL,
  status ENUM('created','running','stopped','crashed','installing') DEFAULT 'created',
  auto_restart TINYINT(1) DEFAULT 1,
  max_restarts INT DEFAULT 5,
  restart_count INT DEFAULT 0,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE site_content (`key` VARCHAR(80) PRIMARY KEY, value JSON NOT NULL, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP);
CREATE TABLE reviews (id INT AUTO_INCREMENT PRIMARY KEY, author VARCHAR(80), body TEXT, rating TINYINT, is_visible TINYINT(1) DEFAULT 1);
CREATE TABLE faqs (id INT AUTO_INCREMENT PRIMARY KEY, question VARCHAR(255), answer TEXT, sort_order INT DEFAULT 0);
CREATE TABLE contact_messages (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80),
  email VARCHAR(255),
  message TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  thread_id VARCHAR(120) NULL,
  sender VARCHAR(16) NOT NULL DEFAULT 'user',
  INDEX ix_contact_messages_thread_id (thread_id)
);
CREATE TABLE auth_tokens (id INT AUTO_INCREMENT PRIMARY KEY, user_id INT NOT NULL, kind ENUM('verify','reset') NOT NULL, token_hash CHAR(64) NOT NULL, expires_at DATETIME NOT NULL, used TINYINT(1) DEFAULT 0, FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE);
CREATE TABLE system_logs (id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id INT NULL, action VARCHAR(80), detail TEXT, ip VARCHAR(45), created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, INDEX(action), INDEX(created_at));
INSERT INTO plans (name, price_monthly, bot_slots, cpu_limit, ram_mb, storage_mb, sort_order) VALUES
 ('Starter',0,1,0.25,256,512,1),('Pro',4.99,3,0.5,512,2048,2),('Elite',9.99,10,1.0,1024,5120,3);
