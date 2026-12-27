#include "test_mqtt.h"
#include <fcntl.h>
#include <unistd.h>

namespace esphome::mbg_test_mqtt {

void TestMqtt::setup() { this->fd_ = ::open(this->path_.c_str(), O_RDWR | O_NONBLOCK | O_NOCTTY); }

void TestMqtt::loop() {
  char buf[512];
  ssize_t n;
  while ((n = ::read(this->fd_, buf, sizeof(buf))) > 0)
    this->in_.append(buf, n);
  size_t nl;
  while ((nl = this->in_.find('\n')) != std::string::npos) {
    std::string line = this->in_.substr(0, nl);
    this->in_.erase(0, nl + 1);
    size_t tab = line.find('\t');
    if (tab == std::string::npos)
      continue;
    std::string topic = line.substr(0, tab), payload = line.substr(tab + 1);
    if (topic == "!connect" || topic == "!disconnect") {
      this->connected_ = topic == "!connect";
      for (auto &cb : this->connected_ ? this->up_ : this->down_)
        cb();
      continue;
    }
    for (auto &sub : this->subs_) {
      if (sub.first == topic)
        json::parse_json(payload, [&](JsonObject root) -> bool {
          sub.second(root);
          return true;
        });
    }
  }
}

void TestMqtt::publish(const std::string &topic, const std::string &payload) {
  std::string line = topic + "\t" + payload + "\n";
  (void) ::write(this->fd_, line.data(), line.size());
}

}  // namespace esphome::mbg_test_mqtt
