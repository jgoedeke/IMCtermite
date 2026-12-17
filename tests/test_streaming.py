#!/usr/bin/env python3
"""
Tests for the new streaming/chunking functionality in IMCtermite
"""

import pytest
import numpy as np

from tests.assertions import (
    assert_chunk_start_progression,
    assert_exact_allclose,
    assert_event_chunks_match_eager,
    assert_streamed_numeric_matches_eager,
)
from tests.sample_manifest import (
    DATASET_A_DIR as DATASET_A,
    EVENTS_DIR,
    IMC3_DIR,
    MIXED_MULTI_EVENT_SAMPLE_CASES,
    MULTI_CHANNEL_NUMERIC_EVENT_SAMPLES,
    require_sample,
    SUPPORTED_IMC2_NUMERIC_EVENT_SAMPLES,
    SUPPORTED_TSA_EVENT_SAMPLE_NAMES,
    TSA_DIR,
    SUPPORTED_IMC3_NUMERIC_EVENT_SAMPLES,
    imc2_shared_packed_buffer,
)

try:
    from imctermite import ImcTermite
except ImportError:
    pytest.skip("imctermite module not built - run 'make python-build' first", allow_module_level=True)

class TestStreaming:
    """Test iter_channel_numpy functionality"""

    @pytest.mark.parametrize(
        "sample_name",
        [
            "imc2_event_numeric_varied_metadata.dat",
            "imc3_event_numeric_varied_metadata.dat",
        ],
    )
    def test_numeric_event_sample_chunks_match_eager_api(self, sample_name):
        sample_file = require_sample(EVENTS_DIR / sample_name)
        parser = ImcTermite(str(sample_file).encode())
        channel, = parser.get_channels_metadata()
        eager = parser.get_channel_events(channel.uuid)
        with pytest.raises(ValueError, match="chunk_samples must be greater than zero"):
            next(parser.iter_numeric_event_samples(channel.uuid, chunk_samples=0))
        chunks = list(parser.iter_numeric_event_samples(channel.uuid, chunk_samples=257))

        assert chunks
        for event_index, event in enumerate(eager["events"]):
            event_chunks = [chunk for chunk in chunks if chunk["event_index"] == event_index]
            assert event_chunks
            assert [chunk["sample_start"] for chunk in event_chunks] == [
                sum(len(part["y"]) for part in event_chunks[:index])
                for index in range(len(event_chunks))
            ]
            assert all(chunk["event_sample_count"] == len(event["y"]) for chunk in event_chunks)
            assert all(chunk["timestamp"] == event["timestamp"] for chunk in event_chunks)
            assert_exact_allclose(
                np.concatenate([chunk["x"] for chunk in event_chunks]),
                event["x"],
            )
            assert_exact_allclose(
                np.concatenate([chunk["y"] for chunk in event_chunks]),
                event["y"],
            )

    def test_large_numeric_event_samples_use_bounded_memory(self, tmp_path):
        import struct
        import subprocess
        import sys

        if sys.platform != "linux":
            pytest.skip("address-space limit regression check requires Linux")

        sample_count = 4_000_000
        source = require_sample(EVENTS_DIR / "imc2_event_numeric_single_minimal.dat")
        data = bytearray(source.read_bytes())

        def replace_block(raw, key, payload):
            marker = f"|{key},".encode("ascii")
            start = raw.index(marker)
            end = raw.index(b";", start) + 1
            block = f"|{key},1,{len(payload)},".encode("ascii") + payload + b";"
            return raw[:start] + block + raw[end:]

        value_bytes = struct.pack("<f", 1.5) * sample_count
        data = replace_block(
            data,
            "Cb",
            f"1,0,1,1,0,{len(value_bytes)},0,{len(value_bytes)},1,-1,0,".encode("ascii"),
        )
        data = replace_block(data, "CS", b"1," + value_bytes)

        event_list = b"|CV,1,76,1,1,"
        record_start = data.index(event_list) + len(event_list)
        struct.pack_into("<I", data, record_start + 4, sample_count)

        sample = tmp_path / "imc2_large_numeric_event.dat"
        sample.write_bytes(data)
        script = """
import os
import resource
import sys
from imctermite import ImcTermite

parser = ImcTermite(sys.argv[1])
metadata, = parser.get_channels_metadata()
baseline = int(open("/proc/self/statm").read().split()[0]) * os.sysconf("SC_PAGE_SIZE")
limit = baseline + 64 * 1024 * 1024
resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
assert metadata.kind == "numeric_event"
assert metadata.sample_count == 1
expected_count = int(sys.argv[2])
chunk_samples = 100_000
sample_start = 0
for chunk in parser.iter_numeric_event_samples(metadata.uuid, chunk_samples=chunk_samples):
    count = len(chunk["y"])
    assert chunk["event_index"] == 0
    assert chunk["sample_start"] == sample_start
    assert chunk["event_sample_count"] == expected_count
    assert count <= chunk_samples
    assert chunk["y"][0] == chunk["y"][-1] == 1.5
    assert chunk["x"][0] == chunk["xstart"]
    assert chunk["x"][-1] == chunk["xstart"] + (count - 1) * chunk["xstepwidth"]
    sample_start += count
assert sample_start == expected_count
"""
        result = subprocess.run(
            [sys.executable, "-c", script, str(sample), str(sample_count)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr

    @pytest.mark.parametrize("chunk_rows", [1, 2, 4])
    @pytest.mark.parametrize("mode", ["raw", "scaled"])
    def test_shared_interleaved_buffer_chunks(self, imc2_shared_packed_buffer, chunk_rows, mode):
        parser = ImcTermite(imc2_shared_packed_buffer)
        channel = parser.get_channels(include_data=False)[0]
        chunks = list(parser.iter_channel_numpy(channel["uuid"], chunk_rows=chunk_rows, mode=mode))
        assert_chunk_start_progression(chunks, "y")
        timestamps = np.array([14650, 94647, 174668, 254679, 334653, 414679], dtype=np.uint64)
        values = np.array([0, 0, 0, 0, 0, 55], dtype=np.int16)
        if mode == "scaled":
            timestamps = timestamps * 0.0000125
            values = values * 0.03125
        else:
            assert all(chunk["x"].dtype == np.uint64 for chunk in chunks)
            assert all(chunk["y"].dtype == np.int16 for chunk in chunks)
        assert_exact_allclose(np.concatenate([chunk["x"] for chunk in chunks]), timestamps)
        assert_exact_allclose(np.concatenate([chunk["y"] for chunk in chunks]), values)
        without_x = list(parser.iter_channel_numpy(channel["uuid"], chunk_rows=chunk_rows, mode=mode, include_x=False))
        assert all("x" not in chunk for chunk in without_x)
        assert_exact_allclose(np.concatenate([chunk["y"] for chunk in without_x]), values)

    @pytest.fixture
    def imc_instance(self):
        """Create IMC instance with sample file"""
        sample_file = require_sample(DATASET_A / "datasetA_1.raw")
        return ImcTermite(str(sample_file).encode())

    @pytest.fixture
    def first_channel_uuid(self, imc_instance):
        """Get UUID of the first channel"""
        channels = imc_instance.get_channels(include_data=False)
        assert len(channels) > 0
        return channels[0]['uuid']

    def test_iter_channel_numpy_scaled(self, imc_instance, first_channel_uuid):
        """Test default scaled streaming"""
        # Get ground truth via old method
        full_channels = imc_instance.get_channels(include_data=True)
        target_channel = next(ch for ch in full_channels if ch['uuid'] == first_channel_uuid)
        expected_y = np.array(target_channel['ydata'])
        
        # Stream data
        streamed_y = []
        # Encode UUID to bytes for C++ std::string
        uuid_bytes = first_channel_uuid.encode('utf-8')
        for chunk in imc_instance.iter_channel_numpy(uuid_bytes, chunk_rows=100):
            assert 'y' in chunk
            assert isinstance(chunk['y'], np.ndarray)
            assert chunk['y'].dtype == np.float64 # Scaled should be float64
            streamed_y.append(chunk['y'])
            
        full_streamed_y = np.concatenate(streamed_y)
        
        # Compare
        np.testing.assert_allclose(full_streamed_y, expected_y, rtol=1e-4)

    def test_iter_channel_numpy_raw(self, imc_instance, first_channel_uuid):
        """Test raw streaming"""
        # We can't easily compare raw values to scaled values without knowing the factor/offset
        # But we can check types and consistency
        
        streamed_y_raw = []
        uuid_bytes = first_channel_uuid.encode('utf-8')
        for chunk in imc_instance.iter_channel_numpy(uuid_bytes, chunk_rows=100, mode="raw"):
            assert 'y' in chunk
            assert isinstance(chunk['y'], np.ndarray)
            # Raw type depends on file, but shouldn't necessarily be float64 unless the raw data is float
            streamed_y_raw.append(chunk['y'])
            
        full_streamed_y_raw = np.concatenate(streamed_y_raw)
        
        # Ensure we got data
        assert len(full_streamed_y_raw) > 0

    def test_chunking_behavior(self, imc_instance, first_channel_uuid):
        """Test that small chunks work correctly"""
        # Get total length
        channels = imc_instance.get_channels(include_data=False)
        # We don't have direct access to length in metadata without loading, 
        # but we can infer it from a full load or just count
        
        chunk_size = 10
        uuid_bytes = first_channel_uuid.encode('utf-8')
        chunks = list(imc_instance.iter_channel_numpy(uuid_bytes, chunk_rows=chunk_size))
        
        # Check that most chunks are of size 10
        for i, chunk in enumerate(chunks[:-1]): # All but last should be full
            assert len(chunk['y']) == chunk_size
            
        # Check continuity of 'start' index
        expected_start = 0
        for chunk in chunks:
            assert chunk['start'] == expected_start
            expected_start += len(chunk['y'])

    def test_include_x_parameter(self, imc_instance, first_channel_uuid):
        """Test include_x=False"""
        uuid_bytes = first_channel_uuid.encode('utf-8')
        for chunk in imc_instance.iter_channel_numpy(uuid_bytes, include_x=False, chunk_rows=100):
            assert 'y' in chunk
            assert 'x' not in chunk

    def test_invalid_channel_uuid(self, imc_instance):
        """Test behavior with invalid UUID"""
        with pytest.raises(RuntimeError, match="channel does not exist:non-existent-uuid"):
            list(imc_instance.iter_channel_numpy(b"non-existent-uuid"))

    def test_imc3_xy_streaming_matches_full_load(self):
        """IMC3 XY fixtures should stream the same x/y values as the eager API."""
        sample_file = require_sample(IMC3_DIR / "imc3_xy_dataset.dat")

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=True)[0]

        streamed = list(imc.iter_channel_numpy(channel["uuid"].encode("utf-8"), chunk_rows=64))
        assert_streamed_numeric_matches_eager(streamed, channel["xdata"], channel["ydata"])

    def test_sanitized_imc3_streaming_matches_full_load(self):
        """Sanitized streamed IMC3 fixtures should stream the same values as the eager API."""
        sample_file = require_sample(IMC3_DIR / "imc3_sanitized_02.raw")

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=True)[0]

        streamed = list(imc.iter_channel_numpy(channel["uuid"].encode("utf-8"), chunk_rows=257))
        assert_streamed_numeric_matches_eager(streamed, channel["xdata"], channel["ydata"])

    @pytest.mark.parametrize("sample_name", SUPPORTED_TSA_EVENT_SAMPLE_NAMES)
    def test_tsa_streaming_is_rejected(self, sample_name):
        sample_file = require_sample(TSA_DIR / sample_name)

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=False)[0]

        with pytest.raises(RuntimeError, match="event channel streaming"):
            next(imc.iter_channel_numpy(channel["uuid"].encode("utf-8"), chunk_rows=16))

    @pytest.mark.parametrize(
        "sample_name,_expected_length",
        SUPPORTED_IMC2_NUMERIC_EVENT_SAMPLES + SUPPORTED_IMC3_NUMERIC_EVENT_SAMPLES,
    )
    @pytest.mark.parametrize("chunk_rows", [1, 4])
    def test_imc_numeric_iter_channel_events_matches_eager_api(self, sample_name, _expected_length, chunk_rows):
        sample_file = require_sample(EVENTS_DIR / sample_name)

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=False)[0]
        eager = imc.get_channel_events(channel["uuid"])
        streamed = list(imc.iter_channel_events(channel["uuid"], chunk_rows=chunk_rows))

        assert_chunk_start_progression(streamed, "events")
        streamed_events = [event for chunk in streamed for event in chunk["events"]]
        assert len(streamed_events) == len(eager["events"])
        for streamed_event, eager_event in zip(streamed_events, eager["events"]):
            assert streamed_event["timestamp"] == eager_event["timestamp"]
            assert streamed_event["xstart"] == eager_event["xstart"]
            assert streamed_event["xstepwidth"] == eager_event["xstepwidth"]
            assert_exact_allclose(streamed_event["x"], eager_event["x"])
            assert_exact_allclose(streamed_event["y"], eager_event["y"])

    @pytest.mark.parametrize(
        "sample_name,expected_groups,_expected_lengths",
        MULTI_CHANNEL_NUMERIC_EVENT_SAMPLES,
    )
    @pytest.mark.parametrize("chunk_rows", [1, 4])
    def test_multi_channel_numeric_event_streams_match_eager_api(self, sample_name, expected_groups, _expected_lengths, chunk_rows):
        sample_file = require_sample(EVENTS_DIR / sample_name)

        imc = ImcTermite(str(sample_file).encode())
        channels = imc.get_channels(include_data=False)

        assert [channel["group"]["name"] for channel in channels] == expected_groups
        for channel in channels:
            eager = imc.get_channel_events(channel["uuid"])
            streamed = list(imc.iter_channel_events(channel["uuid"], chunk_rows=chunk_rows))

            assert_chunk_start_progression(streamed, "events")
            streamed_events = [event for chunk in streamed for event in chunk["events"]]
            assert len(streamed_events) == len(eager["events"])
            for streamed_event, eager_event in zip(streamed_events, eager["events"]):
                assert streamed_event["timestamp"] == eager_event["timestamp"]
                assert streamed_event["xstart"] == eager_event["xstart"]
                assert streamed_event["xstepwidth"] == eager_event["xstepwidth"]
                assert_exact_allclose(streamed_event["x"], eager_event["x"])
                assert_exact_allclose(streamed_event["y"], eager_event["y"])

    @pytest.mark.parametrize(
        "sample_name,expected_groups,expected_types,_expected_lengths",
        MIXED_MULTI_EVENT_SAMPLE_CASES,
    )
    @pytest.mark.parametrize("chunk_rows", [1, 4])
    def test_mixed_numeric_and_multiple_event_streams_match_eager_api(
        self,
        sample_name,
        expected_groups,
        expected_types,
        _expected_lengths,
        chunk_rows,
    ):
        sample_file = require_sample(EVENTS_DIR / sample_name)

        imc = ImcTermite(str(sample_file).encode())
        channels = imc.get_channels(include_data=False)

        assert [channel["group"]["name"] for channel in channels] == expected_groups
        assert [channel["channel_type"] for channel in channels] == expected_types
        for channel in channels[1:]:
            eager = imc.get_channel_events(channel["uuid"])
            streamed = list(imc.iter_channel_events(channel["uuid"], chunk_rows=chunk_rows))

            assert_chunk_start_progression(streamed, "events")
            streamed_events = [event for chunk in streamed for event in chunk["events"]]
            assert len(streamed_events) == len(eager["events"])
            for streamed_event, eager_event in zip(streamed_events, eager["events"]):
                assert streamed_event["timestamp"] == eager_event["timestamp"]
                assert streamed_event["xstart"] == eager_event["xstart"]
                assert streamed_event["xstepwidth"] == eager_event["xstepwidth"]
                assert_exact_allclose(streamed_event["x"], eager_event["x"])
                assert_exact_allclose(streamed_event["y"], eager_event["y"])

    @pytest.mark.parametrize("sample_name", SUPPORTED_TSA_EVENT_SAMPLE_NAMES)
    @pytest.mark.parametrize("chunk_rows", [1, 4])
    def test_iter_channel_events_matches_eager_api(self, sample_name, chunk_rows):
        sample_file = require_sample(TSA_DIR / sample_name)

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=False)[0]
        eager = imc.get_channel_events(channel["uuid"])

        streamed = list(imc.iter_channel_events(channel["uuid"].encode("utf-8"), chunk_rows=chunk_rows))
        assert_event_chunks_match_eager(streamed, eager)

    @pytest.mark.parametrize("sample_name", SUPPORTED_TSA_EVENT_SAMPLE_NAMES)
    def test_iter_channel_events_can_skip_timestamps(self, sample_name):
        sample_file = require_sample(TSA_DIR / sample_name)

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=False)[0]

        chunks = list(imc.iter_channel_events(channel["uuid"], include_timestamps=False, chunk_rows=2))

        assert_chunk_start_progression(chunks, "texts")
        assert [text for chunk in chunks for text in chunk["texts"]] == imc.get_channel_events(channel["uuid"])["texts"]
        assert all("timestamps" not in chunk for chunk in chunks)

    def test_iter_channel_events_rejects_numeric_channels(self):
        sample_file = require_sample(DATASET_A / "datasetA_1.raw")

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=False)[0]

        with pytest.raises(RuntimeError, match="channel is numeric"):
            next(imc.iter_channel_events(channel["uuid"].encode("utf-8"), chunk_rows=16))
