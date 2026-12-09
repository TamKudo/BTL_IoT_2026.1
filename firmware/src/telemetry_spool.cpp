#include "telemetry_spool.h"

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <dirent.h>
#include <vector>
#ifdef _WIN32
#include <io.h>
#else
#include <unistd.h>
#endif

namespace {
constexpr uint8_t kMagic[] = {'T', 'Q', 1};
constexpr size_t kHeaderSize = sizeof(kMagic) + 2 + 4;

uint32_t checksum(const char *payload, size_t length) {
  uint32_t hash = 2166136261u;
  for (size_t i = 0; i < length; ++i) {
    hash = (hash ^ static_cast<uint8_t>(payload[i])) * 16777619u;
  }
  return hash;
}

bool syncFile(FILE *file) {
  if (fflush(file) != 0) return false;
#ifdef _WIN32
  return _commit(_fileno(file)) == 0;
#else
  return fsync(fileno(file)) == 0;
#endif
}

enum class ReadResult { Record, End, Invalid };

ReadResult readRecord(FILE *file, char *payload, size_t &length) {
  uint8_t header[kHeaderSize];
  const size_t count = fread(header, 1, sizeof(header), file);
  if (count == 0 && feof(file)) return ReadResult::End;
  if (count != sizeof(header) || memcmp(header, kMagic, sizeof(kMagic)) != 0) {
    return ReadResult::Invalid;
  }
  length = header[3] | (static_cast<size_t>(header[4]) << 8);
  if (!length || length > TelemetrySpool::kMaxPayload ||
      fread(payload, 1, length, file) != length) {
    return ReadResult::Invalid;
  }
  uint32_t expected = 0;
  for (size_t i = 0; i < 4; ++i) {
    expected |= static_cast<uint32_t>(header[5 + i]) << (8 * i);
  }
  return checksum(payload, length) == expected ? ReadResult::Record : ReadResult::Invalid;
}
}  // namespace

std::string TelemetrySpool::path(uint32_t id) const {
  char name[24];
  snprintf(name, sizeof(name), "/tq-%08lx.bin", static_cast<unsigned long>(id));
  return directory_ + name;
}

bool TelemetrySpool::begin(const char *directory) {
  healthy_ = false;
  directory_ = directory;
  segments_.clear();
  pending_ = 0;
  peekEnd_ = 0;
  DIR *entries = opendir(directory);
  if (!entries) return false;
  std::vector<uint32_t> ids;
  while (const dirent *entry = readdir(entries)) {
    unsigned long id;
    int consumed = 0;
    if (sscanf(entry->d_name, "tq-%8lx.bin%n", &id, &consumed) == 1 && consumed == 15 &&
        entry->d_name[consumed] == '\0') {
      ids.push_back(static_cast<uint32_t>(id));
    }
  }
  closedir(entries);
  std::sort(ids.begin(), ids.end());
  char payload[kMaxPayload];
  for (uint32_t id : ids) {
    FILE *file = fopen(path(id).c_str(), "rb");
    if (!file) return false;
    Segment segment{id};
    size_t length;
    ReadResult result;
    while ((result = readRecord(file, payload, length)) == ReadResult::Record) {
      ++segment.records;
    }
    const bool closed = fclose(file) == 0;
    if (!closed || result != ReadResult::End || segment.records > kSegmentRecords) return false;
    if (!segments_.empty() && segments_.back().records != kSegmentRecords) return false;
    segments_.push_back(segment);
    pending_ += segment.records;
    // At most one already acknowledged prefix can be recovered on top of a full queue.
    if (pending_ > kCapacity + kSegmentRecords - 1) return false;
  }
  healthy_ = true;
  return true;
}

TelemetrySpool::Result TelemetrySpool::append(const char *payload, size_t length) {
  if (!healthy_ || !length || length > kMaxPayload) return Result::Error;
  if (pending_ >= kCapacity) return Result::Full;
  if (segments_.empty() || segments_.back().records == kSegmentRecords) {
    if (!segments_.empty() && segments_.back().id == UINT32_MAX) {
      fail();
      return Result::Error;
    }
    const uint32_t id = segments_.empty() ? 1 : segments_.back().id + 1;
    segments_.push_back(Segment{id});
  }
  Segment &segment = segments_.back();
  FILE *file = fopen(path(segment.id).c_str(), "ab");
  if (!file) {
    fail();
    return Result::Error;
  }
  uint8_t header[kHeaderSize];
  memcpy(header, kMagic, sizeof(kMagic));
  header[3] = length & 0xff;
  header[4] = length >> 8;
  const uint32_t hash = checksum(payload, length);
  for (size_t i = 0; i < 4; ++i) header[5 + i] = hash >> (8 * i);
  const bool written = fwrite(header, 1, sizeof(header), file) == sizeof(header) &&
                       fwrite(payload, 1, length, file) == length && syncFile(file);
  const bool closed = fclose(file) == 0;
  if (!written || !closed) {
    fail();
    return Result::Error;
  }
  ++segment.records;
  ++pending_;
  return Result::Stored;
}

bool TelemetrySpool::peek(char *payload, size_t &length) {
  if (!healthy_ || !pending_) return false;
  const Segment &segment = segments_.front();
  FILE *file = fopen(path(segment.id).c_str(), "rb");
  if (!file) return fail();
  const bool read = fseek(file, segment.readOffset, SEEK_SET) == 0 &&
                    readRecord(file, payload, length) == ReadResult::Record;
  const long end = ftell(file);
  const bool closed = fclose(file) == 0;
  if (!read || end <= segment.readOffset || !closed) return fail();
  peekEnd_ = end;
  return true;
}

bool TelemetrySpool::acknowledge() {
  if (!healthy_ || !pending_ || !peekEnd_) return false;
  Segment &segment = segments_.front();
  segment.readOffset = peekEnd_;
  ++segment.acknowledged;
  --pending_;
  peekEnd_ = 0;
  if (segment.acknowledged == kSegmentRecords) {
    if (std::remove(path(segment.id).c_str()) != 0) return fail();
    segments_.pop_front();
  }
  return true;
}
