// multi-bus-gateway-esphome — a UART on a TCP port (see __init__.py).
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
#pragma once

#include <deque>
#include <memory>
#include <string>
#include <vector>

#include "esphome/components/json/json_util.h"
#include "esphome/components/socket/socket.h"
#include "esphome/components/uart/uart.h"
#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/core/helpers.h"

namespace esphome::mbg_serial_bridge {

enum Access : uint8_t { ACCESS_NONE = 0, ACCESS_READ = 1, ACCESS_READ_WRITE = 2 };

/// One request on the bus from MQTT, and how to read its answer.
struct Transaction {
  std::string tag;             // the caller's "ref", echoed back
  std::vector<uint8_t> request;
  uint32_t timeout_ms{1000};
  bool modbus{false};          // check the CRC and decode the answer
  uint8_t unit{0}, fc{0};
};

class SerialBridge : public Component, public uart::UARTDevice {
 public:
  void set_port(uint16_t port) { this->port_ = port; }
  void set_buffer_size(size_t size) { this->buffer_size_ = size; }
  void set_access(Access access) { this->access_ = access; }
  void set_client_timeout(uint32_t ms) { this->client_timeout_ms_ = ms; }
  void add_on_reply_callback(std::function<void(std::string)> &&cb) { this->reply_cb_.add(std::move(cb)); }

  void setup() override;
  void loop() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::AFTER_WIFI; }

  /// A transaction from MQTT: {"ref", "hex", "timeout_ms"} or {"ref", "modbus": {...}, "timeout_ms"}.
  void command(JsonObjectConst x);

  bool has_client() const { return this->client_ != nullptr; }
  uint32_t bytes_to_bus() const { return this->bytes_to_bus_; }
  uint32_t bytes_from_bus() const { return this->bytes_from_bus_; }
  uint32_t takeovers() const { return this->takeovers_; }

 protected:
  void accept_();
  void from_client_();
  void from_bus_();
  void send_();
  void discard_bus_();
  void drop_(const char *why);
  void expire_();
  void quarantine_(uint32_t until);
  void release_held_();
  void start_txn_();
  void finish_txn_(const char *status);
  void reply_(const std::string &tag, const char *status, const char *detail);
  bool line_free_();

  uint16_t port_{4196};
  size_t buffer_size_{512};
  Access access_{ACCESS_NONE};
  uint32_t gap_ms_{2};
  uint32_t frame_ms_{0};  // the time a full buffer takes on the line
  uint32_t client_timeout_ms_{3000};
  std::unique_ptr<socket::ListenSocket> listen_;
  std::unique_ptr<socket::Socket> client_;
  std::vector<uint8_t> rx_;  // from the bus, sent when the line goes quiet
  size_t rx_len_{0};
  uint32_t last_rx_{0};
  // the TCP client's request owns the line until its answer is delivered, or until this deadline
  uint32_t client_busy_until_{0};
  // the line answers a request nobody waits for any more: its bytes are dropped and
  // nobody writes until a whole frame of them has passed, or until this deadline
  bool stale_{false};
  bool stale_bytes_{false};
  uint32_t stale_until_{0};
  std::vector<uint8_t> held_;  // the client's bytes, held while the line is someone else's
  std::deque<Transaction> queue_;
  bool txn_running_{false};
  Transaction txn_;
  uint32_t txn_started_{0};
  uint32_t bytes_to_bus_{0};
  uint32_t bytes_from_bus_{0};
  uint32_t takeovers_{0};
  HighFrequencyLoopRequester high_freq_;
  CallbackManager<void(std::string)> reply_cb_;
};

class ReplyTrigger : public Trigger<std::string> {
 public:
  explicit ReplyTrigger(SerialBridge *parent) {
    parent->add_on_reply_callback([this](std::string x) { this->trigger(x); });
  }
};

}  // namespace esphome::mbg_serial_bridge
