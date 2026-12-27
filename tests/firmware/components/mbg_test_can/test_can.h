#pragma once
#include <string>
#include "esphome/components/canbus/canbus.h"

namespace esphome::mbg_test_can {

class TestCan : public canbus::Canbus {
 public:
  void set_path(const std::string &path) { this->path_ = path; }

 protected:
  bool setup_internal() override;
  canbus::Error send_message(struct canbus::CanFrame *frame) override;
  canbus::Error read_message(struct canbus::CanFrame *frame) override;
  std::string path_;
  int fd_{-1};
  std::string in_;
};

}  // namespace esphome::mbg_test_can
