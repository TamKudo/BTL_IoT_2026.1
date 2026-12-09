#include "telemetry_spool.h"

#include <cassert>
#include <filesystem>
#include <fstream>
#include <string>

namespace fs = std::filesystem;
using Result = TelemetrySpool::Result;

std::string sample(size_t seq) {
  return "{\"boot_id\":\"B1\",\"seq\":" + std::to_string(seq) + "}";
}

void put(TelemetrySpool &queue, size_t seq) {
  const auto payload = sample(seq);
  assert(queue.append(payload.data(), payload.size()) == Result::Stored);
}

void expectFront(TelemetrySpool &queue, const std::string &expected) {
  char payload[TelemetrySpool::kMaxPayload];
  size_t length = 0;
  assert(queue.peek(payload, length));
  assert(std::string(payload, length) == expected);
}

int main(int argc, char **argv) {
  assert(argc == 2);
  const auto root = fs::path(argv[1]);
  const auto queuePath = (root / "queue").string();
  fs::create_directory(queuePath);
  TelemetrySpool queue;
  assert(!queue.begin((root / "missing").string().c_str()));
  assert(queue.begin(queuePath.c_str()));
  assert(!queue.acknowledge());
  assert(queue.append("", 0) == Result::Error);
  const std::string maximum(TelemetrySpool::kMaxPayload, 'a');
  assert(queue.append(maximum.data(), maximum.size() + 1) == Result::Error);
  assert(queue.append(maximum.data(), maximum.size()) == Result::Stored);
  for (size_t i = 1; i < TelemetrySpool::kCapacity; ++i) put(queue, i);
  assert(queue.append("new", 3) == Result::Full);
  expectFront(queue, maximum);

  // Lost connection after publish and before PUBACK: another instance reads the same head.
  TelemetrySpool restarted;
  assert(restarted.begin(queuePath.c_str()));
  assert(restarted.size() == TelemetrySpool::kCapacity);
  expectFront(restarted, maximum);
  assert(restarted.acknowledge());
  assert(!restarted.acknowledge());
  for (size_t i = 1; i < TelemetrySpool::kSegmentRecords; ++i) {
    expectFront(restarted, sample(i));
    assert(restarted.acknowledge());
  }
  expectFront(restarted, sample(TelemetrySpool::kSegmentRecords));
  assert(restarted.acknowledge());

  // On reset only the reclaimed segment is gone. Replaying an acknowledged prefix is safe.
  TelemetrySpool recovered;
  assert(recovered.begin(queuePath.c_str()));
  assert(recovered.size() == TelemetrySpool::kCapacity - TelemetrySpool::kSegmentRecords);
  for (size_t i = TelemetrySpool::kSegmentRecords; i < TelemetrySpool::kCapacity; ++i) {
    expectFront(recovered, sample(i));
    assert(recovered.acknowledge());
  }
  assert(recovered.size() == 0);
  put(recovered, TelemetrySpool::kCapacity);
  expectFront(recovered, sample(TelemetrySpool::kCapacity));

  // Corruption is visible and leaves the existing data in place.
  const auto broken = root / "broken";
  fs::create_directory(broken);
  const auto badFile = broken / "tq-00000001.bin";
  std::ofstream(badFile, std::ios::binary) << "incomplete";
  TelemetrySpool invalid;
  assert(!invalid.begin(broken.string().c_str()));
  assert(invalid.append("new", 3) == Result::Error);
  assert(fs::file_size(badFile) == 10);
}
