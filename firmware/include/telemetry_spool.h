#pragma once

#include <cstddef>
#include <cstdint>
#include <deque>
#include <string>

// Single writer. Acknowledged prefixes of an unfinished segment can replay after
// reset; the backend deduplicates the unchanged payload.
class TelemetrySpool {
 public:
  static constexpr size_t kCapacity = 1200;
  static constexpr size_t kMaxPayload = 768;
  static constexpr size_t kSegmentRecords = 32;
  enum class Result { Stored, Full, Error };

  bool begin(const char *directory);
  Result append(const char *payload, size_t length);
  bool peek(char *payload, size_t &length);
  bool acknowledge();
  size_t size() const { return pending_; }
  bool healthy() const { return healthy_; }

 private:
  struct Segment {
    explicit Segment(uint32_t segmentId) : id(segmentId) {}
    uint32_t id;
    size_t records = 0;
    size_t acknowledged = 0;
    long readOffset = 0;
  };

  std::string path(uint32_t id) const;
  bool fail() { healthy_ = false; return false; }

  std::string directory_;
  std::deque<Segment> segments_;
  size_t pending_ = 0;
  long peekEnd_ = 0;
  bool healthy_ = false;
};
