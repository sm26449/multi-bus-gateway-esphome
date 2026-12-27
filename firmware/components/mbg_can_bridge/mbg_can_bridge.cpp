// multi-bus-gateway-esphome — a CAN bus on a TCP port as SLCAN (see __init__.py).
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
#include "mbg_can_bridge.h"

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "esphome/core/hal.h"
#include "esphome/core/log.h"

namespace esphome::mbg_can_bridge {

static const char *const TAG = "mbg_can_bridge";
static const size_t ANSWER_ROOM = 32;     // out_ kept free of frames, for the answers to the client's commands
static const size_t ANSWER_MAX = 8;       // the longest answer ("V1013\r")
static const int COMMANDS_PER_LOOP = 16;  // the rest waits for the next loop: the bus is never starved

static int hexval(char c) {
  return (c >= '0' && c <= '9') ? c - '0' : (c >= 'a' && c <= 'f') ? c - 'a' + 10 : (c >= 'A' && c <= 'F') ? c - 'A' + 10 : -1;
}

static bool parse_hex_bytes(const char *s, size_t len, std::vector<uint8_t> &out) {
  if (len % 2)
    return false;
  for (size_t i = 0; i < len; i += 2) {
    int a = hexval(s[i]), b = hexval(s[i + 1]);
    if (a < 0 || b < 0)
      return false;
    out.push_back(a << 4 | b);
  }
  return true;
}

// a CAN id from MQTT: "0x351" or "849", nothing else (no sign, spaces, octal or trailing characters)
static bool parse_id(const char *s, uint32_t &id) {
  bool hex = s[0] == '0' && (s[1] == 'x' || s[1] == 'X');
  const char *p = hex ? s + 2 : s;
  if (*p == 0)
    return false;
  uint32_t v = 0;
  for (; *p; p++) {
    int d = hex ? hexval(*p) : (*p >= '0' && *p <= '9') ? *p - '0' : -1;
    if (d < 0 || v > (0x1FFFFFFFu - d) / (hex ? 16 : 10))
      return false;
    v = v * (hex ? 16 : 10) + d;
  }
  id = v;
  return true;
}

void CanBridge::setup() {
  this->bus_->add_frame_callback([this](const canbus::CanFrame &frame) { this->on_frame_(frame); });
  if (this->port_ == 0)
    return;
  this->out_.reserve(this->buffer_size_);
  this->listen_ = socket::socket_ip_loop_monitored(SOCK_STREAM, 0);
  if (this->listen_ == nullptr) {
    ESP_LOGE(TAG, "No socket for port %u", this->port_);
    this->mark_failed();
    return;
  }
  int one = 1;
  this->listen_->setsockopt(SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
  this->listen_->setblocking(false);
  struct sockaddr_storage addr;
  socklen_t len = socket::set_sockaddr_any(reinterpret_cast<struct sockaddr *>(&addr), sizeof(addr), this->port_);
  if (len == 0 || this->listen_->bind(reinterpret_cast<struct sockaddr *>(&addr), len) != 0 ||
      this->listen_->listen(1) != 0) {
    ESP_LOGE(TAG, "Cannot listen on port %u (errno %d)", this->port_, errno);
    this->mark_failed();
  }
}

void CanBridge::loop() {
  if (this->listen_ == nullptr)
    return;
  this->accept_();
  this->flush_();  // what waits goes first: room for the answers to what comes in
  this->from_client_();
  this->flush_();
}

void CanBridge::on_frame_(const canbus::CanFrame &frame) {
  this->frames_from_bus_++;
  if (this->client_ == nullptr || !this->open_)
    return;
  char buf[32];
  const uint32_t id = frame.can_id;
  const bool rtr = frame.remote_transmission_request;
  size_t dlc = std::min<size_t>(frame.payload_length(), 8);
  int n = frame.use_extended_id ? snprintf(buf, sizeof(buf), "%c%08X%u", rtr ? 'R' : 'T', (unsigned) id, (unsigned) dlc)
              : snprintf(buf, sizeof(buf), "%c%03X%u", rtr ? 'r' : 't', (unsigned) (id & 0x7FF), (unsigned) dlc);
  if (!rtr) {
    for (size_t i = 0; i < dlc; i++)
      n += snprintf(buf + n, sizeof(buf) - n, "%02X", frame.data[i]);
  }
  buf[n++] = '\r';
  if (!this->emit_(buf, n, true))
    this->dropped_++;  // the client is slower than the bus: drop, never grow
}

// the one way to the client, bounded: frames stop short of the room kept for answers
bool CanBridge::emit_(const char *s, size_t n, bool frame) {
  if (this->out_.size() + n > this->buffer_size_ - (frame ? ANSWER_ROOM : 0))
    return false;
  this->out_.append(s, n);
  return true;
}

void CanBridge::accept_() {
  if (!this->listen_->ready())
    return;
  while (true) {
    struct sockaddr_storage src;
    socklen_t src_len = sizeof(src);
    auto sock = this->listen_->accept_loop_monitored(reinterpret_cast<struct sockaddr *>(&src), &src_len);
    if (!sock)
      break;
    char peer[socket::SOCKADDR_STR_LEN];
    sock->getpeername_to(peer);
    if (this->client_ != nullptr) {
      ESP_LOGW(TAG, "%s takes the bus over from the previous client", peer);
      this->takeovers_++;
      this->client_.reset();
    } else {
      ESP_LOGI(TAG, "%s connected", peer);
      this->high_freq_.start();
    }
    sock->setblocking(false);
    int one = 1;
    sock->setsockopt(IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    this->client_ = std::move(sock);
    this->open_ = false;  // SLCAN: frames flow after O (or L)
    this->listen_only_ = false;
    this->got_.clear();
    this->got_pos_ = 0;
    this->in_.clear();
    this->in_long_ = false;
    this->out_.clear();
  }
}

void CanBridge::from_client_() {
  for (int done = 0; this->client_ != nullptr && done < COMMANDS_PER_LOOP;) {
    if (this->got_pos_ >= this->got_.size()) {
      if (!this->client_->ready())
        return;
      char buf[128];
      ssize_t n = this->client_->read(buf, sizeof(buf));
      if (n > 0) {
        this->got_.assign(buf, n);
        this->got_pos_ = 0;
      } else if (n == 0) {
        this->drop_("closed by the client");
        return;
      } else if (errno == EAGAIN || errno == EWOULDBLOCK) {
        return;
      } else {
        this->drop_("read error");
        return;
      }
    }
    char c = this->got_[this->got_pos_];
    if (c == '\r' || c == '\n') {
      if (!this->in_.empty() || this->in_long_) {
        if (this->out_.size() + ANSWER_MAX > this->buffer_size_)
          return;  // its answer would not fit: once the client reads, it is taken
        if (this->in_long_)
          this->emit_("\a", 1, false);
        else
          this->slcan_(this->in_);
        done++;
      }
      this->in_.clear();
      this->in_long_ = false;
    } else if (this->in_.size() < 64) {
      this->in_.push_back(c);
    } else {
      this->in_long_ = true;  // no SLCAN command is this long
    }
    this->got_pos_++;
  }
}

// one SLCAN command: answer "\r" (ok), "z\r"/"Z\r" (frame sent) or "\a" (refused)
void CanBridge::slcan_(const std::string &line) {
  const char *ok = "\r", *no = "\a";
  const char *answer = no;
  char status[8];
  switch (line[0]) {
    case 'O':
      this->open_ = true;
      this->listen_only_ = false;
      answer = ok;
      break;
    case 'L':
      this->open_ = true;
      this->listen_only_ = true;
      answer = ok;
      break;
    case 'C':
      this->open_ = false;
      answer = ok;
      break;
    case 'S':  // the bit rate is the configuration's: accepted, not changed
    case 's':
    case 'Z':
    case 'M':
    case 'm':
    case 'X':
      answer = ok;
      break;
    case 'V':
      answer = "V1013\r";
      break;
    case 'v':
      answer = "vMBG\r";
      break;
    case 'N':
      answer = "NMBG1\r";
      break;
    case 'F':
      // the status flags: bit 3 (data overrun) when frames were dropped since the last F
      snprintf(status, sizeof(status), "F%02X\r", this->dropped_ != this->dropped_told_ ? 0x08 : 0);
      this->dropped_told_ = this->dropped_;
      answer = status;
      break;
    case 't':
    case 'T':
    case 'r':
    case 'R': {
      bool ext = line[0] == 'T' || line[0] == 'R', rtr = line[0] == 'r' || line[0] == 'R';
      size_t idlen = ext ? 8 : 3;
      if (line.size() < 2 + idlen)
        break;
      uint32_t id = 0;
      bool good = true;
      for (size_t i = 1; i <= idlen && good; i++) {
        int v = hexval(line[i]);
        good = v >= 0;
        id = id << 4 | (good ? v : 0);
      }
      int dlc = hexval(line[1 + idlen]);
      std::vector<uint8_t> data;
      if (!good || id > (ext ? 0x1FFFFFFFu : 0x7FFu) || dlc < 0 || dlc > 8)
        break;
      // exactly the frame: a remote request has no data, a data frame its dlc bytes
      if (line.size() != 2 + idlen + (rtr ? 0 : 2 * (size_t) dlc) ||
          (!rtr && !parse_hex_bytes(line.c_str() + 2 + idlen, 2 * dlc, data)))
        break;
      if (rtr)
        data.resize(dlc);
      if (!this->open_ || this->listen_only_ || !this->send_(id, ext, rtr, data))
        break;
      answer = ext ? "Z\r" : "z\r";
      break;
    }
    default:
      break;
  }
  if (answer == no && (line[0] == 't' || line[0] == 'T' || line[0] == 'r' || line[0] == 'R'))
    ESP_LOGW(TAG, "Frame from the client refused: %s", this->allow_tx_ ? "not allowed or malformed" : "sending is off");
  this->emit_(answer, strlen(answer), false);
}

bool CanBridge::may_send_(uint32_t id) const {
  return this->allow_tx_ &&
         (this->tx_ids_.empty() || std::find(this->tx_ids_.begin(), this->tx_ids_.end(), id) != this->tx_ids_.end());
}

bool CanBridge::send_(uint32_t id, bool ext, bool rtr, const std::vector<uint8_t> &data) {
  if (!this->may_send_(id))
    return false;
  if (this->bus_->send_data(id, ext, rtr, data) != canbus::ERROR_OK)
    return false;
  this->frames_to_bus_++;
  return true;
}

void CanBridge::flush_() {
  if (this->client_ == nullptr || this->out_.empty())
    return;
  ssize_t w = this->client_->write(this->out_.data(), this->out_.size());
  if (w > 0) {
    this->out_.erase(0, w);
  } else if (w < 0 && errno != EAGAIN && errno != EWOULDBLOCK) {
    this->drop_("write error");
  }
}

void CanBridge::drop_(const char *why) {
  ESP_LOGI(TAG, "Client gone: %s", why);
  this->client_.reset();
  this->open_ = false;
  this->got_.clear();
  this->got_pos_ = 0;
  this->in_.clear();
  this->in_long_ = false;
  this->out_.clear();
  this->high_freq_.stop();
}

// ── one frame from MQTT ────────────────────────────────────────────────────────
void CanBridge::command(JsonObjectConst x) {
  std::string ref = x["ref"] | "";
  uint32_t id;
  if (x["id"].is<const char *>()) {
    if (!parse_id(x["id"].as<const char *>(), id)) {
      this->result_(ref, "bad_request", "id: a number, or a string like \"0x351\"");
      return;
    }
  } else if (x["id"].is<uint32_t>()) {
    id = x["id"];
  } else {
    this->result_(ref, "bad_request", "id: the frame's CAN id");
    return;
  }
  bool ext = x["ext"] | (id > 0x7FF);
  bool rtr = x["rtr"] | false;
  if (id > (ext ? 0x1FFFFFFFu : 0x7FFu)) {
    this->result_(ref, "bad_request", "id: 11 bits (or ext: true and 29 bits)");
    return;
  }
  std::vector<uint8_t> data;
  if (x["data"].is<JsonArrayConst>()) {
    for (JsonVariantConst v : x["data"].as<JsonArrayConst>()) {
      if (!v.is<uint8_t>()) {
        this->result_(ref, "bad_request", "data: bytes are whole numbers 0–255");
        return;
      }
      data.push_back(v.as<uint8_t>());
    }
  } else if (x["data"].is<const char *>()) {
    const char *s = x["data"];
    std::string h;
    for (; *s; s++)
      if (*s != ' ' && *s != ':')
        h.push_back(*s);
    if (!parse_hex_bytes(h.c_str(), h.size(), data)) {
      this->result_(ref, "bad_request", "data: hex bytes, or a list of numbers");
      return;
    }
  } else if (!x["data"].isNull()) {
    this->result_(ref, "bad_request", "data: hex bytes, or a list of numbers");
    return;
  }
  if (data.size() > 8) {
    this->result_(ref, "bad_request", "data: at most 8 bytes");
    return;
  }
  if (!this->may_send_(id)) {
    this->result_(ref, "refused", this->allow_tx_ ? "this id is not in the node's tx_ids" : "sending is off on this bus");
    return;
  }
  if (!this->send_(id, ext, rtr, data)) {
    this->result_(ref, "error", "the controller did not take the frame (bus off, or its queue full)");
    return;
  }
  this->result_(ref, "sent", "");
}

void CanBridge::result_(const std::string &ref, const char *status, const char *detail) {
  std::string out = json::build_json([&](JsonObject root) {
    root["ref"] = ref;
    root["status"] = status;
    if (*detail)
      root["detail"] = detail;
  });
  if (strcmp(status, "sent") != 0)
    ESP_LOGW(TAG, "Frame from MQTT %s: %s", status, detail);
  this->result_cb_.call(out);
}

void CanBridge::dump_config() {
  ESP_LOGCONFIG(TAG,
                "CAN bridge (SLCAN):\n"
                "  Port: %u%s\n"
                "  Sending: %s%s\n"
                "  Buffer: %u bytes",
                this->port_, this->port_ ? "" : " (none: local only)", this->allow_tx_ ? "allowed" : "off",
                this->allow_tx_ && !this->tx_ids_.empty() ? " (listed ids only)" : "", (unsigned) this->buffer_size_);
}

}  // namespace esphome::mbg_can_bridge
