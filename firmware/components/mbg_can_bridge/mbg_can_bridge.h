// multi-bus-gateway-esphome — a CAN bus on a TCP port as SLCAN (see __init__.py).
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
#pragma once

#include <memory>
#include <string>
#include <vector>

#include "esphome/components/canbus/canbus.h"
#include "esphome/components/json/json_util.h"
#include "esphome/components/socket/socket.h"
#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/core/helpers.h"

namespace esphome::mbg_can_bridge {

class CanBridge : public Component {
 public:
  void set_canbus(canbus::Canbus *bus) { this->bus_ = bus; }
  void set_port(uint16_t port) { this->port_ = port; }
  void set_allow_tx(bool allow) { this->allow_tx_ = allow; }
  void add_tx_id(uint32_t id) { this->tx_ids_.push_back(id); }
  void set_buffer_size(size_t size) { this->buffer_size_ = size; }
  void add_on_result_callback(std::function<void(std::string)> &&cb) { this->result_cb_.add(std::move(cb)); }

  void setup() override;
  void loop() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::AFTER_WIFI; }

  /// One frame from MQTT: {"ref", "id": 849 | "0x351", "ext", "rtr", "data": "0102…" | [1, 2, …]}.
  void command(JsonObjectConst x);

  bool has_client() const { return this->client_ != nullptr; }
  uint32_t frames_from_bus() const { return this->frames_from_bus_; }
  uint32_t frames_to_bus() const { return this->frames_to_bus_; }
  uint32_t dropped() const { return this->dropped_; }

 protected:
  void on_frame_(const canbus::CanFrame &frame);
  void accept_();
  void from_client_();
  void flush_();
  void drop_(const char *why);
  void slcan_(const std::string &line);
  bool emit_(const char *s, size_t n, bool frame);
  bool may_send_(uint32_t id) const;
  bool send_(uint32_t id, bool ext, bool rtr, const std::vector<uint8_t> &data);
  void result_(const std::string &ref, const char *status, const char *detail);

  canbus::Canbus *bus_{nullptr};
  uint16_t port_{4296};
  bool allow_tx_{false};
  std::vector<uint32_t> tx_ids_;
  size_t buffer_size_{4096};
  std::unique_ptr<socket::ListenSocket> listen_;
  std::unique_ptr<socket::Socket> client_;
  bool open_{false};         // the client said O (or L)
  bool listen_only_{false};  // ... L: it sends nothing
  std::string got_;          // bytes read from the client, not yet taken
  size_t got_pos_{0};
  std::string in_;           // the client's partial command
  bool in_long_{false};      // ... longer than any SLCAN command: refused at its end
  std::string out_;          // frames and answers waiting for the client
  uint32_t frames_from_bus_{0};
  uint32_t frames_to_bus_{0};
  uint32_t dropped_{0};
  uint32_t dropped_told_{0};  // dropped_ when the client last asked (F)
  uint32_t takeovers_{0};
  HighFrequencyLoopRequester high_freq_;
  CallbackManager<void(std::string)> result_cb_;
};

class ResultTrigger : public Trigger<std::string> {
 public:
  explicit ResultTrigger(CanBridge *parent) {
    parent->add_on_result_callback([this](std::string x) { this->trigger(x); });
  }
};

}  // namespace esphome::mbg_can_bridge
