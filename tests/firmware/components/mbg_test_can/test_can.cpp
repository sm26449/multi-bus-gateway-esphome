#include "test_can.h"

#include <cstdio>
#include <cstdlib>
#include <fcntl.h>
#include <unistd.h>

namespace esphome::mbg_test_can {

bool TestCan::setup_internal() {
  this->fd_ = ::open(this->path_.c_str(), O_RDWR | O_NONBLOCK | O_NOCTTY);
  return this->fd_ >= 0;
}

canbus::Error TestCan::send_message(struct canbus::CanFrame *f) {
  char line[64];
  int n = snprintf(line, sizeof(line), "%X %d %d ", (unsigned) f->can_id, f->use_extended_id ? 1 : 0,
                   f->remote_transmission_request ? 1 : 0);
  for (int i = 0; i < f->can_data_length_code; i++)
    n += snprintf(line + n, sizeof(line) - n, "%02X", f->data[i]);
  line[n++] = '\n';
  return ::write(this->fd_, line, n) == n ? canbus::ERROR_OK : canbus::ERROR_FAIL;
}

canbus::Error TestCan::read_message(struct canbus::CanFrame *f) {
  char buf[256];
  ssize_t n;
  while ((n = ::read(this->fd_, buf, sizeof(buf))) > 0)
    this->in_.append(buf, n);
  size_t nl = this->in_.find('\n');
  if (nl == std::string::npos)
    return canbus::ERROR_NOMSG;
  std::string line = this->in_.substr(0, nl);
  this->in_.erase(0, nl + 1);
  unsigned id = 0;
  int ext = 0, rtr = 0;
  char hex[20] = {0};
  if (sscanf(line.c_str(), "%x %d %d %19s", &id, &ext, &rtr, hex) < 3)
    return canbus::ERROR_NOMSG;
  f->can_id = id;
  f->use_extended_id = ext;
  f->remote_transmission_request = rtr;
  f->can_data_length_code = 0;
  for (int i = 0; hex[2 * i] && hex[2 * i + 1] && i < 8; i++) {
    char b[3] = {hex[2 * i], hex[2 * i + 1], 0};
    f->data[f->can_data_length_code++] = strtoul(b, nullptr, 16);
  }
  return canbus::ERROR_OK;
}

}  // namespace esphome::mbg_test_can
