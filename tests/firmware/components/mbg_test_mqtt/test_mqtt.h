#pragma once
#include <string>
#include <vector>
#include "esphome/components/json/json_util.h"
#include "esphome/core/automation.h"
#include "esphome/core/component.h"

namespace esphome::mbg_test_mqtt {

class TestMqtt : public Component {
 public:
  void set_path(const std::string &path) { this->path_ = path; }
  void setup() override;
  void loop() override;
  void publish(const std::string &topic, const std::string &payload);
  void on(const std::string &topic, std::function<void(JsonObjectConst)> &&cb) {
    this->subs_.push_back({topic, std::move(cb)});
  }
  void on_link(bool up, std::function<void()> &&cb) { (up ? this->up_ : this->down_).push_back(std::move(cb)); }
  bool is_connected() const { return this->connected_; }

 protected:
  std::string path_, in_;
  int fd_{-1};
  bool connected_{false};
  std::vector<std::function<void()>> up_, down_;
  std::vector<std::pair<std::string, std::function<void(JsonObjectConst)>>> subs_;
};

class MessageTrigger : public Trigger<JsonObjectConst> {
 public:
  MessageTrigger(TestMqtt *parent, const std::string &topic) {
    parent->on(topic, [this](JsonObjectConst x) { this->trigger(x); });
  }
};

class LinkTrigger : public Trigger<> {
 public:
  LinkTrigger(TestMqtt *parent, bool up) {
    parent->on_link(up, [this]() { this->trigger(); });
  }
};

template<typename... Ts> class ConnectedCondition : public Condition<Ts...> {
 public:
  explicit ConnectedCondition(TestMqtt *parent) : parent_(parent) {}
  bool check(const Ts &...x) override { return this->parent_->is_connected(); }

 protected:
  TestMqtt *parent_;
};

}  // namespace esphome::mbg_test_mqtt
