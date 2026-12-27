// multi-bus-gateway-esphome — a UART on a TCP port (see __init__.py).
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
#include "mbg_serial_bridge.h"

#include <algorithm>
#include <cerrno>
#include <cstring>

#include "esphome/core/alloc_helpers.h"  // format_hex
#include "esphome/core/hal.h"
#include "esphome/core/log.h"

namespace esphome::mbg_serial_bridge {

static const char *const TAG = "mbg_serial_bridge";
static const uint32_t GUARD_MS = 100;  // after an unanswered request: a late answer is dropped, not handed on
static const size_t QUEUE_MAX = 8;

static bool due(uint32_t deadline) { return (int32_t) (millis() - deadline) >= 0; }

static uint16_t crc16(const uint8_t *d, size_t n) {
  uint16_t c = 0xFFFF;
  for (size_t i = 0; i < n; i++) {
    c ^= d[i];
    for (int b = 0; b < 8; b++)
      c = (c & 1) ? (c >> 1) ^ 0xA001 : c >> 1;
  }
  return c;
}

static bool parse_hex(const char *s, std::vector<uint8_t> &out) {
  int hi = -1;
  for (; s != nullptr && *s; s++) {
    char ch = *s;
    if (ch == ' ' || ch == ':' || ch == '-')
      continue;
    int v = (ch >= '0' && ch <= '9') ? ch - '0' : (ch >= 'a' && ch <= 'f') ? ch - 'a' + 10
            : (ch >= 'A' && ch <= 'F') ? ch - 'A' + 10 : -1;
    if (v < 0)
      return false;
    if (hi < 0) {
      hi = v;
    } else {
      out.push_back(hi << 4 | v);
      hi = -1;
    }
  }
  return hi < 0 && !out.empty();
}

// a whole number in [lo, hi]; the default when absent. False for anything else (text, 1.5, -1, true).
static bool number(JsonVariantConst v, uint32_t def, uint32_t lo, uint32_t hi, uint32_t &out) {
  if (v.isNull()) {
    out = def;
    return true;
  }
  if (!v.is<uint32_t>())
    return false;
  out = v.as<uint32_t>();
  return out >= lo && out <= hi;
}

void SerialBridge::setup() {
  this->rx_.resize(this->buffer_size_);
  // an RTU frame ends with 3.5 quiet characters of 11 bits
  uint32_t baud = std::max<uint32_t>(this->parent_->get_baud_rate(), 300);
  this->gap_ms_ = std::max<uint32_t>(2, 38500UL / baud + 1);
  this->frame_ms_ = this->buffer_size_ * 11000UL / baud + this->gap_ms_;
  if (this->port_ == 0)
    return;  // MQTT transactions only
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
    return;
  }
}

void SerialBridge::loop() {
  if (this->listen_ != nullptr)
    this->accept_();
  this->expire_();
  this->from_client_();
  this->from_bus_();
  if (!this->line_free_())
    return;
  // the client's waiting bytes first, then a transaction: they take turns
  if (!this->held_.empty())
    this->release_held_();
  else if (!this->queue_.empty())
    this->start_txn_();
}

// nobody owns the line: no transaction, no client request waiting for its answer, no late answer passing
bool SerialBridge::line_free_() {
  return !this->txn_running_ && !this->stale_ && this->client_busy_until_ == 0 && this->rx_len_ == 0 &&
         this->available() == 0;
}

// the client's request had its time: an answer that has not started by now is not its own any more
void SerialBridge::expire_() {
  if (this->client_busy_until_ != 0 && due(this->client_busy_until_) && this->rx_len_ == 0 && this->available() == 0) {
    this->client_busy_until_ = 0;
    this->quarantine_(millis() + GUARD_MS);
  }
}

void SerialBridge::quarantine_(uint32_t until) {
  this->stale_ = true;
  this->stale_bytes_ = false;
  this->stale_until_ = until;
}

void SerialBridge::accept_() {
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
      ESP_LOGW(TAG, "%s takes the line over from the previous client", peer);
      this->takeovers_++;
      this->drop_("taken over");
    } else {
      ESP_LOGI(TAG, "%s connected", peer);
    }
    this->high_freq_.start();
    sock->setblocking(false);
    int one = 1;
    sock->setsockopt(IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    this->client_ = std::move(sock);
    if (!this->txn_running_ && !this->stale_)
      this->discard_bus_();  // bytes from before belong to no request of this client
  }
}

void SerialBridge::from_client_() {
  if (this->client_ == nullptr || !this->client_->ready())
    return;
  uint8_t buf[128];
  // at most a buffer's worth per loop: the rest stays in the socket, and ready() says so again
  for (size_t taken = 0; this->client_ != nullptr && taken < this->buffer_size_;) {
    ssize_t n = this->client_->read(buf, sizeof(buf));
    if (n > 0) {
      taken += n;
      if (!this->txn_running_ && !this->stale_ && this->held_.empty()) {
        this->write_array(buf, n);
        this->bytes_to_bus_ += n;
        this->client_busy_until_ = millis() + this->client_timeout_ms_;
      } else if (this->held_.size() + n > this->buffer_size_) {
        this->drop_("it sent more than the buffer while the line was busy");
      } else {
        this->held_.insert(this->held_.end(), buf, buf + n);  // after the line's owner
      }
    } else if (n == 0) {
      this->drop_("closed by the client");
    } else if (errno == EAGAIN || errno == EWOULDBLOCK) {
      return;
    } else {
      this->drop_("read error");
    }
  }
}

void SerialBridge::release_held_() {
  this->write_array(this->held_.data(), this->held_.size());
  this->bytes_to_bus_ += this->held_.size();
  this->client_busy_until_ = millis() + this->client_timeout_ms_;
  this->held_.clear();
}

void SerialBridge::from_bus_() {
  if (this->stale_) {
    // a late answer: dropped whole; the line is free once it has passed, or at the deadline
    if (this->available() > 0) {
      this->discard_bus_();
      this->last_rx_ = millis();
      this->stale_bytes_ = true;
    }
    bool quiet = millis() - this->last_rx_ >= this->gap_ms_;
    if (quiet && (this->stale_bytes_ || due(this->stale_until_)))
      this->stale_ = false;
    return;
  }
  if (this->client_ == nullptr && !this->txn_running_) {
    this->discard_bus_();
    return;
  }
  size_t room = this->rx_.size() - this->rx_len_;
  size_t n = std::min<size_t>(this->available(), room);
  if (n > 0 && this->read_array(this->rx_.data() + this->rx_len_, n)) {
    this->rx_len_ += n;
    this->bytes_from_bus_ += n;
    this->last_rx_ = millis();
  }
  bool full = this->rx_len_ == this->rx_.size();
  bool quiet = this->rx_len_ > 0 && millis() - this->last_rx_ >= this->gap_ms_;
  if (this->txn_running_) {
    uint32_t ms = millis() - this->txn_started_;
    if (full)
      this->finish_txn_("overflow");
    else if (quiet)
      this->finish_txn_("ok");
    else if (ms >= this->txn_.timeout_ms + (this->rx_len_ ? this->frame_ms_ : 0))
      this->finish_txn_("timeout");  // nothing came, or an answer that never ended
    return;
  }
  if ((quiet || full) && this->client_ != nullptr)
    this->send_();
}

void SerialBridge::send_() {
  ssize_t w = this->client_->write(this->rx_.data(), this->rx_len_);
  if (w > 0) {
    std::memmove(this->rx_.data(), this->rx_.data() + w, this->rx_len_ - w);
    this->rx_len_ -= w;
    if (this->rx_len_ == 0)
      this->client_busy_until_ = 0;  // its answer is delivered: the line is free
  } else if (w < 0 && errno != EAGAIN && errno != EWOULDBLOCK) {
    this->drop_("write error");
  }
}

void SerialBridge::discard_bus_() {
  uint8_t junk[32];
  size_t n;
  while ((n = std::min<size_t>(this->available(), sizeof(junk))) > 0)
    this->read_array(junk, n);
}

void SerialBridge::drop_(const char *why) {
  ESP_LOGI(TAG, "Client gone: %s", why);
  this->client_.reset();
  this->held_.clear();
  if (!this->txn_running_) {
    // its request may still be answered: that answer is nobody's, and nobody talks over it
    if (this->client_busy_until_ != 0 || this->rx_len_ > 0) {
      this->quarantine_(this->client_busy_until_ != 0 ? this->client_busy_until_ : millis());
      this->stale_bytes_ = this->rx_len_ > 0;
    }
    this->rx_len_ = 0;
  }
  this->client_busy_until_ = 0;
  this->high_freq_.stop();
}

// ── transactions (MQTT) ───────────────────────────────────────────────────────
void SerialBridge::command(JsonObjectConst x) {
  std::string tag = x["ref"] | "";
  if (this->access_ == ACCESS_NONE) {
    this->reply_(tag, "refused", "transactions are off for this port (the wizard's MQTT access)");
    return;
  }
  if (this->queue_.size() >= QUEUE_MAX) {
    this->reply_(tag, "busy", "too many transactions waiting");
    return;
  }
  Transaction t;
  t.tag = tag;
  t.timeout_ms = std::min<uint32_t>(std::max<uint32_t>(x["timeout_ms"] | 1000u, 20u), 5000u);
  if (x["modbus"].is<JsonObjectConst>()) {
    JsonObjectConst m = x["modbus"];
    uint32_t unit, fc, addr;
    if (!number(m["unit"], 1, 0, 247, unit) || !number(m["fc"], 3, 0, 255, fc) ||
        !number(m["address"], 0, 0, 65535, addr)) {
      this->reply_(tag, "bad_request", "unit 0–247, fc, and address 0–65535: whole numbers");
      return;
    }
    t.modbus = true;
    t.unit = unit;
    t.fc = fc;
    std::vector<uint8_t> &r = t.request;
    r = {t.unit, t.fc, (uint8_t) (addr >> 8), (uint8_t) addr};
    if (t.fc >= 1 && t.fc <= 4) {
      uint32_t count;
      if (!number(m["count"], 1, 1, t.fc <= 2 ? 2000 : 125, count)) {
        this->reply_(tag, "bad_request", "count: 1–125 registers (1–2000 bits)");
        return;
      }
      r.push_back(count >> 8);
      r.push_back(count & 0xFF);
    } else if (t.fc == 5 || t.fc == 6) {
      JsonVariantConst value = m["value"];
      uint32_t v;
      if (t.fc == 5 && value.is<bool>()) {
        v = value.as<bool>() ? 1 : 0;
      } else if (value.isNull() || !number(value, 0, 0, t.fc == 5 ? 1 : 65535, v)) {
        this->reply_(tag, "bad_request", t.fc == 5 ? "value: true/false or 1/0" : "value: 0–65535");
        return;
      }
      if (t.fc == 5)
        v = v ? 0xFF00 : 0x0000;
      r.push_back(v >> 8);
      r.push_back(v & 0xFF);
    } else if (t.fc == 16) {
      JsonArrayConst vs = m["values"];
      bool good = !vs.isNull() && vs.size() >= 1 && vs.size() <= 123;
      for (JsonVariantConst v : vs)
        good = good && v.is<uint16_t>();
      if (!good) {
        this->reply_(tag, "bad_request", "values: 1–123 registers, each 0–65535");
        return;
      }
      r.push_back(0);
      r.push_back(vs.size());
      r.push_back(vs.size() * 2);
      for (JsonVariantConst v : vs) {
        uint16_t w = v.as<uint16_t>();
        r.push_back(w >> 8);
        r.push_back(w & 0xFF);
      }
    } else {
      this->reply_(tag, "bad_request", "fc: 1, 2, 3, 4, 5, 6 or 16");
      return;
    }
    uint16_t c = crc16(r.data(), r.size());
    r.push_back(c & 0xFF);
    r.push_back(c >> 8);
  } else if (!parse_hex(x["hex"] | "", t.request)) {
    this->reply_(tag, "bad_request", "hex: the frame's bytes in hex, or modbus: {unit, fc, address, …}");
    return;
  }
  if (t.request.size() > this->buffer_size_) {
    this->reply_(tag, "bad_request", "the frame is longer than the port's buffer");
    return;
  }
  uint8_t fc = t.request.size() > 1 ? t.request[1] : 0;
  if (this->access_ == ACCESS_READ && (fc < 1 || fc > 4)) {
    this->reply_(tag, "refused", "this port allows reads only (Modbus functions 1–4)");
    return;
  }
  this->queue_.push_back(std::move(t));
}

void SerialBridge::start_txn_() {
  this->txn_ = std::move(this->queue_.front());
  this->queue_.pop_front();
  this->txn_running_ = true;
  this->rx_len_ = 0;
  this->discard_bus_();
  this->write_array(this->txn_.request.data(), this->txn_.request.size());
  this->bytes_to_bus_ += this->txn_.request.size();
  this->txn_started_ = millis();
  this->high_freq_.start();
}

// what a valid answer to a Modbus request looks like: its length, its count, its echo
static const char *modbus_answer(const Transaction &t, const uint8_t *d, size_t n, JsonObject root) {
  if (n < 5 || crc16(d, n - 2) != (uint16_t) (d[n - 2] | d[n - 1] << 8))
    return "crc_error";
  if (d[0] != t.unit)
    return "wrong_unit";
  if (d[1] == (t.fc | 0x80)) {
    if (n != 5) {
      root["detail"] = "an exception answer is 5 bytes";
      return "bad_answer";
    }
    root["exception"] = d[2];
    return "exception";
  }
  if (d[1] != t.fc)
    return "wrong_function";
  const std::vector<uint8_t> &q = t.request;
  if (t.fc >= 1 && t.fc <= 4) {
    uint16_t count = q[4] << 8 | q[5];
    size_t bytes = t.fc <= 2 ? (count + 7) / 8 : 2 * count;
    if (d[2] != bytes || n != 5 + bytes) {
      root["detail"] = "the answer's length is not that of the count asked for";
      return "bad_answer";
    }
    if (t.fc <= 2) {
      JsonArray bits = root["bits"].to<JsonArray>();
      for (uint16_t i = 0; i < count; i++)
        bits.add((d[3 + i / 8] >> (i % 8)) & 1);
    } else {
      JsonArray regs = root["registers"].to<JsonArray>();
      for (size_t i = 3; i < 3 + bytes; i += 2)
        regs.add((uint16_t) (d[i] << 8 | d[i + 1]));
    }
    return "ok";
  }
  // a write is answered by its own address and value (5, 6), or address and count (16)
  if (n != 8 || std::memcmp(d, q.data(), 6) != 0) {
    root["detail"] = "the answer does not echo the write";
    return "bad_answer";
  }
  return "ok";
}

void SerialBridge::finish_txn_(const char *status) {
  const Transaction &t = this->txn_;
  const uint8_t *d = this->rx_.data();
  size_t n = this->rx_len_;
  uint32_t ms = millis() - this->txn_started_;
  bool answered = strcmp(status, "ok") == 0;
  std::string out = json::build_json([&](JsonObject root) {
    root["ref"] = t.tag;
    root["ms"] = ms;
    root["hex"] = format_hex(d, n);
    const char *st = status;
    if (strcmp(status, "overflow") == 0)
      root["detail"] = "the answer filled the port's buffer: it was cut";
    else if (answered && t.modbus)
      st = modbus_answer(t, d, n, root);
    root["status"] = st;
  });
  this->txn_running_ = false;
  this->rx_len_ = 0;
  if (!answered)
    this->quarantine_(millis() + GUARD_MS);  // whatever the slave still says is no one's
  if (this->client_ == nullptr)
    this->high_freq_.stop();
  this->reply_cb_.call(out);
}

void SerialBridge::reply_(const std::string &tag, const char *status, const char *detail) {
  std::string out = json::build_json([&](JsonObject root) {
    root["ref"] = tag;
    root["status"] = status;
    root["detail"] = detail;
  });
  ESP_LOGW(TAG, "Transaction %s: %s", status, detail);
  this->reply_cb_.call(out);
}

void SerialBridge::dump_config() {
  static const char *const ACCESS_TXT[] = {"none", "read", "read_write"};
  ESP_LOGCONFIG(TAG,
                "Serial bridge:\n"
                "  Port: %u%s\n"
                "  Frame gap: %u ms\n"
                "  Client answer timeout: %u ms\n"
                "  Buffer: %u bytes\n"
                "  MQTT transactions: %s",
                this->port_, this->port_ ? "" : " (none: MQTT only)", (unsigned) this->gap_ms_,
                (unsigned) this->client_timeout_ms_, (unsigned) this->buffer_size_, ACCESS_TXT[this->access_]);
}

}  // namespace esphome::mbg_serial_bridge
