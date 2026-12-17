#!/usr/bin/env python3
"""
End-to-end tests for IMCtermite Python module
"""

import pytest
import os
import tempfile
import csv
import struct
import numpy as np

from tests.assertions import (
    assert_basic_sample_info,
    assert_exact_allclose,
    assert_exact_float_equal,
    REGRESSION_VALUE_ATOL,
    assert_scaled_chunks_match_raw_transform,
    assert_numeric_scaled_matches_raw,
    assert_regression_series_prefix,
    assert_regression_series_suffix,
    assert_tsa_channel_metadata,
    assert_tsa_texts_and_timestamps,
    assert_uniform_numeric_x_axis,
)
from tests.sample_manifest import (
    BASIC_SAMPLE_INFO_CASES,
    DATASET_A_DIR as DATASET_A,
    DATASET_B_DIR as DATASET_B,
    EVENTS_DIR,
    IMC3_TSA_LARGE_INITIAL_SAMPLE_OFFSET,
    IMC3_TSA_LEADING_PARTIAL_SAMPLE,
    IMC3_DIR,
    IMC3_METADATA_SAMPLES,
    IMC3_PARITY_SAMPLES,
    KNOWN_CHANNEL_VALUE_CASES,
    KNOWN_VALUE_CASES,
    MIXED_MULTI_EVENT_SAMPLE_CASES,
    MULTI_CHANNEL_NUMERIC_EVENT_SAMPLES,
    RAW_SCALED_INVARIANT_CHANNEL_CASES,
    SANITIZED_IMC3_DATA_SAMPLES,
    SANITIZED_IMC3_SAMPLES,
    SANITIZED_SINGLE_TO_BUNDLE,
    SAMPLES_DIR,
    SINGLE_NUMERIC_EVENT_EDGE_SAMPLES,
    SUPPORTED_IMC2_NUMERIC_EVENT_SAMPLES,
    SUPPORTED_IMC3_NUMERIC_EVENT_SAMPLES,
    SUPPORTED_TSA_EVENT_SAMPLE_NAMES,
    SUPPORTED_TSA_EVENT_SAMPLES,
    TSA_DIR,
    UNIFORM_X_INVARIANT_CHANNEL_CASES,
    require_sample,
    iter_sample_files,
    imc2_shared_packed_buffer,
    imc2_invalid_packed_buffer,
)

METADATA_DIR = SAMPLES_DIR / "metadata"

try:
    from imctermite import (
        ChannelMetadata,
        FileMetadata,
        GroupMetadata,
        ImcTermite,
        PropertyMetadata,
        TextObjectMetadata,
    )
except ImportError:
    pytest.skip("imctermite module not built - run 'make python-build' first", allow_module_level=True)


class TestModuleImport:
    """Test basic module functionality"""
    
    def test_module_imports(self):
        """Module should import without errors"""
        assert ImcTermite is not None
    
    def test_can_instantiate(self):
        """Should create instance with valid file"""
        sample_file = require_sample(DATASET_A / "datasetA_1.raw")
        
        imc = ImcTermite(str(sample_file).encode())
        assert imc is not None


class TestIMC2BlockBoundaries:
    @pytest.mark.parametrize("with_following_block", [False, True])
    def test_marker_bytes_at_end_of_sample_payload(self, tmp_path, with_following_block):
        source = require_sample(SAMPLES_DIR / "components" / "imc2_component_payload_block_marker.dat")
        data = source.read_bytes()
        if with_following_block:
            data += b"|NL,1,10,1252,0x407;"
        sample = tmp_path / "block-marker.dat"
        sample.write_bytes(data)

        parser = ImcTermite(sample)
        channel = next(ch for ch in parser.get_channels_metadata() if ch.name == "SixByteXY")
        values = parser.get_channel_data(channel.uuid, mode="raw", include_x=True)
        assert values["x"][-1] == int.from_bytes(b"|N\x03\x00\x00\x00", "little")
        if with_following_block:
            assert parser.get_file_metadata().language_code == "0x407"

    def test_marker_bytes_after_sample_block_are_still_rejected(self, tmp_path):
        source = require_sample(SAMPLES_DIR / "components" / "imc2_component_payload_block_marker.dat")
        sample = tmp_path / "trailing-marker.dat"
        sample.write_bytes(source.read_bytes() + b"\x00|N\xde\x00")
        with pytest.raises(RuntimeError, match="invalid block or corrupt buffer"):
            ImcTermite(sample)


class TestChannelListing:
    """Test channel metadata retrieval"""
    
    @pytest.fixture
    def imc_instance(self):
        """Create IMC instance with sample file"""
        sample_file = require_sample(DATASET_A / "datasetA_1.raw")
        return ImcTermite(str(sample_file).encode())
    
    def test_get_channel_list(self, imc_instance):
        """Should return list of channel metadata"""
        channels = imc_instance.get_channels(include_data=False)
        assert isinstance(channels, list)
        assert len(channels) > 0
    
    def test_channel_metadata_structure(self, imc_instance):
        """Channel metadata should have required fields"""
        channels = imc_instance.get_channels(include_data=False)
        first_channel = channels[0]
        
        # Check for expected keys
        required_keys = ['name', 'uuid', 'channel_type']
        for key in required_keys:
            assert key in first_channel, f"Missing key: {key}"

        assert first_channel['channel_type'] == 'numeric'

    @pytest.mark.parametrize(
        "sample_path",
        [
            DATASET_A / "datasetA_1.raw",
            IMC3_DIR / "imc3_sampleA.dat",
        ],
    )
    def test_typed_channel_metadata_matches_existing_dictionary(self, sample_path):
        sample = require_sample(sample_path)
        parser = ImcTermite(sample)
        existing = parser.get_channels(include_data=False)[0]

        metadata = parser.get_channel_metadata(existing["uuid"])

        assert isinstance(metadata, ChannelMetadata)
        assert metadata.schema_version == 1
        assert metadata.uuid == existing["uuid"]
        assert metadata.name == (existing["name"] or existing["group"]["name"])
        assert metadata.source_name == existing["name"]
        assert metadata.y_numeric_type == int(existing["datatype"])
        assert metadata.y_significant_bits == int(existing["significantbits"])
        assert metadata.sample_count == parser.get_channel_length(existing["uuid"])
        assert metadata.x_step_width == float(existing["xstepwidth"])
        assert metadata.y_factor == float(existing["factor"])
        assert metadata.group_name == existing["group"]["name"]

    def test_typed_channel_metadata_list_preserves_file_order(self):
        sample = require_sample(SAMPLES_DIR / "exampleB.raw")
        parser = ImcTermite(sample)

        existing = parser.get_channels(include_data=False)
        metadata = parser.get_channels_metadata()

        assert [channel.uuid for channel in metadata] == [channel["uuid"] for channel in existing]
        assert [channel.name for channel in metadata] == [
            channel["name"] or channel["group"]["name"] for channel in existing
        ]

    def test_get_channel_data(self, imc_instance):
        """Should return channel data with xdata and ydata"""
        channels = imc_instance.get_channels(include_data=True)
        assert isinstance(channels, list)
        assert len(channels) > 0
        
        first_channel = channels[0]
        assert 'xdata' in first_channel
        assert 'ydata' in first_channel
        assert isinstance(first_channel['xdata'], list)
        assert isinstance(first_channel['ydata'], list)
        assert len(first_channel['xdata']) == len(first_channel['ydata'])

    def test_imc2_multichannel_order_matches_file_order(self):
        """IMC2 get_channels should preserve source-file channel order."""
        sample_file = require_sample(SAMPLES_DIR / "exampleB.raw")

        imc = ImcTermite(str(sample_file).encode())
        channels = imc.get_channels(include_data=False)

        assert [channel['group']['name'] for channel in channels] == ['kanal1', 'kanal2', 'E06_6_121']
        assert [int(channel['uuid']) for channel in channels] == sorted(int(channel['uuid']) for channel in channels)

    @pytest.mark.parametrize("format_name", ["imc2", "imc3"])
    def test_xy_units_come_from_the_stored_components(self, format_name):
        sample = require_sample(SAMPLES_DIR / "components" / f"{format_name}_component_payload_6byte.dat")
        parser = ImcTermite(sample)
        xy = next(channel for channel in parser.get_channels_metadata() if channel.dimension == 2)
        legacy = next(channel for channel in parser.get_channels(False) if channel["uuid"] == xy.uuid)

        assert (xy.x_unit, xy.y_unit) == ("s", "count")
        assert (legacy["xunit"], legacy["yunit"]) == ("s", "count")

    @pytest.mark.parametrize(
        "sample_path",
        [
            SAMPLES_DIR / "sample_x_precision.raw",
            SAMPLES_DIR / "XY_dataset_example.dat",
            IMC3_DIR / "imc3_xy_dataset.dat",
            IMC3_DIR / "imc3_sanitized_bundle.dat",
        ],
    )
    def test_channel_x_bounds_match_legacy_data(self, sample_path):
        parser = ImcTermite(require_sample(sample_path))
        bounds = {
            channel["uuid"]: parser.get_channel_x_bounds(channel["uuid"])
            for channel in parser.get_channels(include_data=False)
        }

        for channel in parser.get_channels(include_data=True):
            expected = (min(channel["xdata"]), max(channel["xdata"])) if channel["xdata"] else None
            assert bounds[channel["uuid"]] == expected

    def test_channel_x_bounds_reject_unknown_and_event_channels(self):
        parser = ImcTermite(require_sample(EVENTS_DIR / "imc2_event_numeric_single_minimal.dat"))
        with pytest.raises(RuntimeError, match="channel does not exist"):
            parser.get_channel_x_bounds("missing")
        channel = parser.get_channels(include_data=False)[0]
        with pytest.raises(RuntimeError, match="event channel"):
            parser.get_channel_x_bounds(channel["uuid"])


class TestContainerMetadata:
    @pytest.mark.parametrize(
        "sample_name",
        ["imc2_object_and_file_metadata.dat", "imc3_object_and_file_metadata.dat"],
    )
    def test_typed_container_metadata_matches_fixture(self, sample_name):
        parser = ImcTermite(require_sample(METADATA_DIR / sample_name))

        file_metadata = parser.get_file_metadata()
        groups = parser.get_groups_metadata()
        text_objects = parser.get_text_objects_metadata()
        channels = parser.get_channels_metadata()

        assert isinstance(file_metadata, FileMetadata)
        assert file_metadata.producer == "Famos"
        assert file_metadata.comment == "file comment: metadata fixture"
        assert groups == [GroupMetadata(1, 1, "MetadataGroup", "group comment")]
        assert text_objects == [TextObjectMetadata(
            1,
            1,
            "Readme",
            "text object comment",
            "metadata fixture text object",
        )]
        assert len(channels) == 1
        assert isinstance(channels[0], ChannelMetadata)
        assert channels[0].name == "Signal"
        assert channels[0].description == ""
        assert channels[0].properties == (
            PropertyMetadata(1, "Fixture.Text", "alpha,beta", 0, 0),
            PropertyMetadata(1, "Fixture.Integer", "212", 1, 0),
            PropertyMetadata(1, "Fixture.Real", "21.5", 2, 0),
            PropertyMetadata(1, "Fixture.Boolean", "1", 5, 0),
        )


class TestDataIntegrity:
    """Test data extraction and validation"""
    
    @pytest.fixture
    def sample_data(self):
        """Load sample file and extract data"""
        sample_file = require_sample(DATASET_A / "datasetA_1.raw")
        
        imc = ImcTermite(str(sample_file).encode())
        return imc.get_channels(include_data=True)
    
    def test_data_arrays_not_empty(self, sample_data):
        """Data arrays should not be empty"""
        for channel in sample_data:
            assert len(channel['xdata']) > 0
            assert len(channel['ydata']) > 0
    
    def test_data_values_are_numeric(self, sample_data):
        """All data values should be numeric"""
        for channel in sample_data:
            for x in channel['xdata'][:10]:  # Check first 10
                assert isinstance(x, (int, float))
            for y in channel['ydata'][:10]:
                assert isinstance(y, (int, float))
            for val in channel['ydata']:
                assert isinstance(val, (int, float))


class TestIMC3Support:
    """Test positive IMC3 loading via the public Python API."""

    @staticmethod
    def _mutated_imc3_sample(tmp_path, name: str, mutator):
        source = require_sample(IMC3_DIR / "imc3_sanitized_02.raw")
        data = bytearray(source.read_bytes())
        mutator(data)
        sample = tmp_path / name
        sample.write_bytes(data)
        return sample

    @staticmethod
    def _replace_imc3_token(data: bytearray, old: bytes, new: bytes) -> None:
        assert len(old) == len(new)
        offset = data.find(old)
        assert offset != -1, f"token not found: {old!r}"
        data[offset:offset + len(old)] = new

    @staticmethod
    def _cs1_offset(data: bytearray) -> int:
        offset = data.find(b"|CS1")
        assert offset != -1, "|CS1 not found"
        return offset

    @pytest.mark.parametrize(
        "imc2_name,imc3_name",
        IMC3_PARITY_SAMPLES,
    )
    def test_imc3_samples_match_imc2_integrity(self, imc2_name, imc3_name):
        """Paired IMC2 and IMC3 fixtures should expose the same numeric content."""
        imc2_sample = require_sample(SAMPLES_DIR / imc2_name)
        imc3_sample = require_sample(IMC3_DIR / imc3_name)

        imc2 = ImcTermite(str(imc2_sample).encode())
        imc3 = ImcTermite(str(imc3_sample).encode())

        imc2_channels = imc2.get_channels(include_data=False)
        imc3_channels = imc3.get_channels(include_data=False)

        assert len(imc2_channels) == len(imc3_channels)

        for imc2_channel, imc3_channel in zip(imc2_channels, imc3_channels):
            assert imc2.get_channel_length(imc2_channel["uuid"]) == imc3.get_channel_length(imc3_channel["uuid"])
            assert imc2_channel.get("datatype") == imc3_channel.get("datatype")
            assert imc2_channel.get("xunit") == imc3_channel.get("xunit")
            assert_exact_float_equal(imc2_channel.get("xstepwidth", 0.0), imc3_channel.get("xstepwidth", 0.0))
            assert_exact_float_equal(imc2_channel.get("xoffset", 0.0), imc3_channel.get("xoffset", 0.0))
            assert_exact_float_equal(imc2_channel.get("factor", 1.0), imc3_channel.get("factor", 1.0))
            assert_exact_float_equal(imc2_channel.get("offset", 0.0), imc3_channel.get("offset", 0.0))

            imc2_data = imc2.get_channel_data(imc2_channel["uuid"], include_x=True)
            imc3_data = imc3.get_channel_data(imc3_channel["uuid"], include_x=True)

            assert_exact_allclose(imc2_data["x"], imc3_data["x"], equal_nan=True)
            assert_exact_allclose(imc2_data["y"], imc3_data["y"], equal_nan=True)

    @pytest.mark.parametrize(
        "sample_name,expected_names",
        IMC3_METADATA_SAMPLES,
    )
    def test_imc3_metadata_listing(self, sample_name, expected_names):
        sample = require_sample(IMC3_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channels = imc.get_channels(include_data=False)

        assert [channel["name"] for channel in channels] == expected_names

    def test_imc3_include_data_extracts_xy_values(self):
        sample = require_sample(IMC3_DIR / "imc3_xy_dataset.dat")

        imc = ImcTermite(str(sample).encode())
        channels = imc.get_channels(include_data=True)

        assert len(channels) == 1
        channel = channels[0]
        assert len(channel["xdata"]) == len(channel["ydata"]) > 0
        assert channel["xdata"][0] != channel["xdata"][1]
        assert channel["ydata"][0] != channel["ydata"][1]

    def test_imc3_previous_samples_key_reuses_earlier_component(self, tmp_path):
        source_path = require_sample(IMC3_DIR / "imc3_xy_dataset.dat")
        source = source_path.read_bytes()
        reference = ImcTermite(source_path)
        uuid = reference.get_channels_metadata()[0].uuid
        expected = reference.get_channel_data(uuid)
        y_raw = reference.get_channel_data(uuid, include_x=False, mode="raw")["y"]

        raw_begin = source.index(b"|RN1") + 4
        raw_end = source.index(b"|RE1")
        descriptor_begin = source.index(b"|CC1")
        descriptor_end = len(source) - 32
        y_bytes, x_bytes = source[raw_begin:raw_begin + y_raw.nbytes], source[raw_begin + y_raw.nbytes:raw_end]
        reversed_y = y_raw[::-1].tobytes()

        second = bytearray(source[descriptor_begin:descriptor_end])
        second[4:8] = struct.pack("<I", 2)
        trigger = second.index(b"|CH1") + 40
        second[trigger:trigger] = b"|Cq1" + struct.pack("<IIHH", 0, int(uuid), 0, 1)
        second = second.replace(b"circle", b"mirror")

        metadata = bytearray(source[raw_end:descriptor_end])
        counts = metadata.index(b"|CA1")
        struct.pack_into("<II", metadata, counts + 8, 2, 2)
        raw = source[:raw_begin] + y_bytes + x_bytes + reversed_y
        footer = bytearray(source[descriptor_end:])
        footer[8:16] = struct.pack("<Q", len(raw))
        sample = tmp_path / "imc3_previous_samples.dat"
        sample.write_bytes(raw + metadata + second + footer)

        parser = ImcTermite(sample)
        first, mirrored = parser.get_channels_metadata()
        data = parser.get_channel_data(mirrored.uuid)

        assert mirrored.name == "mirror"
        assert mirrored.sample_count == first.sample_count == len(expected["y"])
        assert_exact_allclose(data["x"], expected["x"])
        assert_exact_allclose(data["y"], expected["y"][::-1])
        assert_exact_allclose(parser.get_channel_data(first.uuid)["y"], expected["y"])

        third = bytearray(second)
        struct.pack_into("<I", third, 4, 3)
        struct.pack_into("<I", third, third.index(b"|Cq1") + 8, 2)
        struct.pack_into("<II", metadata, counts + 8, 3, 3)
        raw += reversed_y
        struct.pack_into("<Q", footer, 8, len(raw))
        invalid = tmp_path / "chained_reference.dat"
        invalid.write_bytes(raw + metadata + second + third + footer)
        with pytest.raises(RuntimeError, match="itself shared"):
            ImcTermite(invalid)

    def test_imc3_skips_offline_envelopes_and_famos_variables(self, tmp_path):
        source_path = require_sample(IMC3_DIR / "imc3_sampleB.dat")
        source = source_path.read_bytes()
        reference = ImcTermite(source_path)
        uuid = reference.get_channels_metadata()[0].uuid
        expected = np.tile(reference.get_channel_data(uuid)["y"], 4)
        y_raw = np.tile(reference.get_channel_data(uuid, include_x=False, mode="raw")["y"], 4)

        raw_begin = source.index(b"|RN1") + 4
        raw_end = source.index(b"|RE1")
        descriptor_begin = source.index(b"|CC1")
        descriptor_end = len(source) - 32
        reduction = 1024
        envelope = np.array(
            [(block.min(), block.max()) for block in np.array_split(y_raw, range(reduction, len(y_raw), reduction))],
            dtype=y_raw.dtype,
        ).tobytes()

        def channel(index: int, name: bytes, envelope_bytes: int, previous_samples: bytes = b"") -> bytes:
            descriptor = bytearray(source[descriptor_begin:descriptor_end])
            struct.pack_into("<I", descriptor, 4, index)
            trigger = descriptor.index(b"|CH1")
            struct.pack_into("<I", descriptor, trigger + 4, reduction if envelope_bytes else 0)
            struct.pack_into("<QQQ", descriptor, trigger + 16, y_raw.nbytes, y_raw.nbytes, envelope_bytes)
            descriptor[trigger + 40:trigger + 40] = previous_samples
            return bytes(descriptor).replace(b"VehicleSpeed_HS", name)

        def text(value: bytes, length_format: str = "<H") -> bytes:
            return struct.pack(length_format, len(value)) + value

        famos_variables = (
            b"|CV1" + struct.pack("<Id", 0, 0.0) + struct.pack("<d", 1.5) + bytes([8])
            + text(b"Gain") + text(b"") + text(b"V")
            + b"|CT1" + struct.pack("<II", 0, 2) + text(b"Labels") + text(b"")
            + text(b"first", "<I") + text(b"second", "<I")
        )
        metadata = bytearray(source[raw_end:descriptor_begin])
        struct.pack_into("<IIII", metadata, metadata.index(b"|CA1") + 8, 3, 3, 1, 1)
        descriptors = (
            channel(1, b"VehicleSpeed_HS", len(envelope))
            + channel(2, b"VehicleSpeed_RV", 0)
            + channel(3, b"VehicleSpeed_SH", len(envelope), b"|Cq1" + struct.pack("<IIHH", int(uuid), 0, 0, 0))
        )
        raw = source[:raw_begin] + y_raw.tobytes() + envelope + y_raw[::-1].tobytes()
        footer = bytearray(source[descriptor_end:])
        struct.pack_into("<Q", footer, 8, len(raw))
        sample = tmp_path / "imc3_envelopes.dat"
        sample.write_bytes(raw + metadata + famos_variables + descriptors + footer)

        parser = ImcTermite(sample)
        original, reversed_channel, shared = parser.get_channels_metadata()

        assert [original.name, reversed_channel.name, shared.name] == [
            "VehicleSpeed_HS", "VehicleSpeed_RV", "VehicleSpeed_SH"
        ]
        assert_exact_allclose(parser.get_channel_data(original.uuid)["y"], expected)
        assert_exact_allclose(parser.get_channel_data(reversed_channel.uuid)["y"], expected[::-1])
        assert_exact_allclose(parser.get_channel_data(shared.uuid)["y"], expected)

        invalid = bytearray(sample.read_bytes())
        struct.pack_into("<I", invalid, invalid.index(b"|CH1", len(raw)) + 4, 0)
        invalid_sample = tmp_path / "imc3_envelopes_invalid.dat"
        invalid_sample.write_bytes(invalid)
        with pytest.raises(RuntimeError, match="envelope bytes require a reduction factor"):
            ImcTermite(invalid_sample)

    def test_imc3_rejects_compressed_files(self, tmp_path):
        sample = tmp_path / "compressed_imc3.dat"
        sample.write_bytes(
            b"|imc3,1;"
            + b"|CB1"
            + struct.pack("<IIBBBBhHHH", 1, 2, 0, 0, 0, 1, 0, 0, 1, 0)
        )

        with pytest.raises(RuntimeError, match="unsupported IMC3 compression"):
            ImcTermite(str(sample).encode())

    def test_imc3_rejects_unknown_pre_raw_metadata_key(self, tmp_path):
        sample = self._mutated_imc3_sample(
            tmp_path,
            "imc3_bad_pre_raw_key.raw",
            lambda data: self._replace_imc3_token(data, b"|CP1", b"|ZZ1"),
        )

        with pytest.raises(RuntimeError, match="unsupported IMC3 pre-raw metadata key"):
            ImcTermite(str(sample).encode())

    def test_imc3_rejects_unknown_trailing_metadata_key(self, tmp_path):
        sample = self._mutated_imc3_sample(
            tmp_path,
            "imc3_bad_trailing_key.raw",
            lambda data: self._replace_imc3_token(data, b"|CS1", b"|ZZ1"),
        )

        with pytest.raises(RuntimeError, match="unsupported IMC3 trailing metadata key"):
            ImcTermite(str(sample).encode())

    def test_imc3_skips_length_delimited_channel_extension(self, tmp_path):
        source = require_sample(TSA_DIR / "imc3_TsaChannel.dat")
        original = ImcTermite(source)
        original_channel, = original.get_channels_metadata()
        original_events = original.get_channel_events(original_channel.uuid)
        payload = bytes.fromhex(
            "696d632d6266000181000000789ce3620002f66020918f0363038d208211c600822019"
            "0626060611309b052aa600a11ef87131303a073903997e404df1401a00a4500769"
        )

        def mutate(data: bytearray) -> None:
            offset = data.find(b"|CN1")
            assert offset != -1
            extension = b"|CX1" + struct.pack("<I", len(payload)) + payload
            footer_target_offset = len(data) - 24
            re_offset = struct.unpack_from("<Q", data, footer_target_offset)[0]
            data[offset:offset] = extension
            if offset <= re_offset:
                struct.pack_into("<Q", data, len(data) - 24, re_offset + len(extension))

        data = bytearray(source.read_bytes())
        mutate(data)
        sample = tmp_path / "imc3_cx1_channel_extension.raw"
        sample.write_bytes(data)
        parser = ImcTermite(sample)
        channel, = parser.get_channels_metadata()

        assert channel.kind == "tsa_event"
        assert channel.name == original_channel.name
        assert channel.sample_count == original_channel.sample_count
        events = parser.get_channel_events(channel.uuid)
        assert events["texts"] == original_events["texts"]
        np.testing.assert_array_equal(events["timestamps"], original_events["timestamps"])

    def test_imc3_rejects_summary_envelope_data(self, tmp_path):
        def mutate(data: bytearray) -> None:
            offset = self._cs1_offset(data) + 32
            data[offset:offset + 8] = struct.pack("<Q", 1)

        sample = self._mutated_imc3_sample(tmp_path, "imc3_envelope_summary.raw", mutate)

        with pytest.raises(RuntimeError, match="envelope data is not implemented"):
            ImcTermite(str(sample).encode())

    def test_imc3_rejects_summary_byte_count_mismatch(self, tmp_path):
        def mutate(data: bytearray) -> None:
            offset = self._cs1_offset(data) + 16
            original = struct.unpack("<Q", data[offset:offset + 8])[0]
            data[offset:offset + 8] = struct.pack("<Q", original + 8)

        sample = self._mutated_imc3_sample(tmp_path, "imc3_bad_summary_size.raw", mutate)

        with pytest.raises(RuntimeError, match="summary total bytes do not match parsed chunk data"):
            ImcTermite(str(sample).encode())

    @pytest.mark.parametrize("sample_name,expected_channel_count", SANITIZED_IMC3_SAMPLES)
    def test_sanitized_imc3_metadata_listing(self, sample_name, expected_channel_count):
        sample = require_sample(IMC3_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channels = imc.get_channels(include_data=False)

        assert len(channels) == expected_channel_count
        assert all(imc.get_channel_length(channel["uuid"]) == 148836 for channel in channels)

    @pytest.mark.parametrize("sample_name", SANITIZED_IMC3_DATA_SAMPLES)
    def test_sanitized_imc3_channel_data_extracts_samples(self, sample_name):
        sample = require_sample(IMC3_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channel = imc.get_channels(include_data=False)[0]
        data = imc.get_channel_data(channel["uuid"], include_x=True)

        assert len(data["x"]) == len(data["y"]) == 148836
        assert_exact_float_equal(data["x"][0], 0.0)
        assert float(data["x"][1]) > float(data["x"][0])

    @pytest.mark.parametrize("single_name,bundle_index", SANITIZED_SINGLE_TO_BUNDLE)
    def test_sanitized_single_channels_match_bundle(self, single_name, bundle_index):
        single_sample = require_sample(IMC3_DIR / single_name)
        bundle_sample = require_sample(IMC3_DIR / "imc3_sanitized_bundle.dat")

        single = ImcTermite(str(single_sample).encode())
        bundle = ImcTermite(str(bundle_sample).encode())

        single_channel = single.get_channels(include_data=False)[0]
        bundle_channel = bundle.get_channels(include_data=False)[bundle_index]

        assert single.get_channel_length(single_channel["uuid"]) == bundle.get_channel_length(bundle_channel["uuid"])
        assert single_channel.get("datatype") == bundle_channel.get("datatype")
        assert single_channel.get("xunit") == bundle_channel.get("xunit")
        assert single_channel.get("yunit") == bundle_channel.get("yunit")
        assert_exact_float_equal(single_channel.get("xstepwidth", 0.0), bundle_channel.get("xstepwidth", 0.0))
        assert_exact_float_equal(single_channel.get("xoffset", 0.0), bundle_channel.get("xoffset", 0.0))
        assert_exact_float_equal(single_channel.get("factor", 1.0), bundle_channel.get("factor", 1.0))
        assert_exact_float_equal(single_channel.get("offset", 0.0), bundle_channel.get("offset", 0.0))

        single_scaled = single.get_channel_data(single_channel["uuid"], include_x=True)
        bundle_scaled = bundle.get_channel_data(bundle_channel["uuid"], include_x=True)
        assert_exact_allclose(single_scaled["x"], bundle_scaled["x"], equal_nan=True)
        assert_exact_allclose(single_scaled["y"], bundle_scaled["y"], equal_nan=True)

        single_raw = single.get_channel_data(single_channel["uuid"], include_x=False, mode="raw")
        bundle_raw = bundle.get_channel_data(bundle_channel["uuid"], include_x=False, mode="raw")
        np.testing.assert_array_equal(single_raw["y"], bundle_raw["y"])


class TestTSASupport:
    """Regression coverage for TSA event channels in IMC2 and IMC3 containers."""

    @pytest.mark.parametrize("sample_name,expected_length", SUPPORTED_TSA_EVENT_SAMPLES)
    def test_tsa_metadata_listing(self, sample_name, expected_length):
        sample = require_sample(TSA_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channels = imc.get_channels(include_data=False)

        assert len(channels) == 1
        assert_tsa_channel_metadata(imc, channels[0], expected_length)

    def test_tsa_imc2_and_imc3_match(self):
        imc2_sample = require_sample(TSA_DIR / "imc2_TsaChannel.dat")
        imc3_sample = require_sample(TSA_DIR / "imc3_TsaChannel.dat")

        imc2_channel = ImcTermite(str(imc2_sample).encode()).get_channels(include_data=True)[0]
        imc3_channel = ImcTermite(str(imc3_sample).encode()).get_channels(include_data=True)[0]

        assert imc2_channel["datatype"] == imc3_channel["datatype"] == "10"
        assert imc2_channel["channel_type"] == imc3_channel["channel_type"] == "event"
        assert imc2_channel["textdata"] == imc3_channel["textdata"] == ["hello", "0123456789"]
        assert_exact_allclose(imc2_channel["xdata"], imc3_channel["xdata"])

    @pytest.mark.parametrize("tail_bytes", [4, 8])
    def test_imc2_tsa_preserves_complete_samples_before_partial_tail(self, tmp_path, tail_bytes, capfd):
        source = require_sample(TSA_DIR / "imc2_TsaChannel.dat")
        block = TestChannelStateRegression._block
        header = source.read_bytes().split(b"|CS,")[0]
        payload = struct.pack("<HH", 0, 4)
        for tick in range(1, 17):
            payload += struct.pack("<HHI4s", 12, tick, 0, b"TEST")
        payload += struct.pack("<HHI", 12, 17, 0)[:tail_bytes]
        header = header.replace(
            block("Cb", "1,0,1,1,0,40,0,40,1,0,0,"),
            block("Cb", f"1,0,1,1,0,{len(payload)},0,{len(payload)},1,0,0,"),
        )
        sample = tmp_path / "imc2_tsa_partial_tail.dat"
        sample.write_bytes(header + block("CS", b"1," + payload))

        parser = ImcTermite(sample)
        channel, = parser.get_channels_metadata()
        assert channel.sample_count == 16
        assert f"incomplete final TSA sample ({tail_bytes} of 12 bytes)" in capfd.readouterr().err
        events = parser.get_channel_events(channel.uuid)
        assert events["texts"] == ["TEST"] * 16
        assert_exact_allclose(events["timestamps"], np.arange(1, 17) * 0.001)

    def test_tsa_payload_without_sample_boundary_has_no_events(self, tmp_path):
        # Synch_Next of the first cluster points at the end of the payload: every
        # byte belongs to a sample that started before the recording window.
        stale = bytes(range(12))
        payload = struct.pack("<HH", 0, 4 + len(stale)) + stale
        block = TestChannelStateRegression._block
        raw = block("CF", "1", version=2) + block("CK", "1,1")
        raw += block("CG", "1,1,1")
        raw += block("CD", "1,1,0,,0,0,0,0,0", version=2)
        raw += block("NT", "1,1,2020,0,0,0")
        raw += block("CC", "1,1")
        raw += block("CP", "1,6,10,48,0,0,1,0")
        raw += block("Cb", f"1,0,1,1,0,{len(payload)},0,{len(payload)},1,0,0,")
        raw += block("CR", "1,0.0000125,0,1,1,s")
        raw += block("CN", "0,0,0,2,Rx,0,")
        raw += block("CS", b"1," + payload)
        sample = tmp_path / "tsa_without_sample_boundary.dat"
        sample.write_bytes(raw)

        imc = ImcTermite(sample)
        channel = imc.get_channels(include_data=True)[0]

        assert channel["channel_type"] == "event"
        assert channel["textdata"] == []
        assert imc.get_channel_length(channel["uuid"]) == 0
        assert imc.get_channel_events(channel["uuid"])["texts"] == []

        invalid = tmp_path / "tsa_boundary_past_end.dat"
        invalid.write_bytes(raw.replace(block("CS", b"1," + payload),
                                        block("CS", b"1," + struct.pack("<HH", 0, len(payload) + 4) + stale)))
        with pytest.raises(RuntimeError, match="initial sample offset exceeds"):
            ImcTermite(invalid)

    @pytest.mark.parametrize("first_boundary", [512, 544, 1056])
    def test_tsa_first_boundary_counts_physical_sync_headers(self, tmp_path, first_boundary):
        source = require_sample(TSA_DIR / "imc2_TsaChannel.dat")
        block = TestChannelStateRegression._block
        header, records = source.read_bytes().split(b"|CS,1,42,1,")
        prefix = bytearray(first_boundary)
        for start in range(0, first_boundary, 512):
            struct.pack_into("<HH", prefix, start, 0, first_boundary - start)
        if first_boundary % 512 == 0:
            prefix += struct.pack("<HH", 0, 4)
        payload = prefix + records[4:-1]
        header = header.replace(
            block("Cb", "1,0,1,1,0,40,0,40,1,0,0,"),
            block("Cb", f"1,0,1,1,0,{len(payload)},0,{len(payload)},1,0,0,"),
        )
        sample = tmp_path / "imc2_tsa_multicluster_start.dat"
        sample.write_bytes(header + block("CS", b"1," + payload))

        parser = ImcTermite(sample)
        channel, = parser.get_channels_metadata()
        events = parser.get_channel_events(channel.uuid)
        assert events["texts"] == ["hello", "0123456789"]
        assert_exact_allclose(events["timestamps"], np.array([20.0, 40.0]))

    @pytest.mark.parametrize(
        "sample_name,expected_name,expected_length,expected_x_first,expected_text_first,expected_x_last,expected_text_last",
        [
            (
                IMC3_TSA_LEADING_PARTIAL_SAMPLE[0],
                IMC3_TSA_LEADING_PARTIAL_SAMPLE[1],
                IMC3_TSA_LEADING_PARTIAL_SAMPLE[2],
                [0.006675, 0.0107875, 0.01475, 0.0186375, 0.022875, 0.0268125, 0.0307375, 0.034625],
                [
                    'RX COM1: **99P3',
                    'RX COM1: {ABQ"X',
                    'RX COM1: }A`@DN',
                    'RX COM1: *99P3',
                    'RX COM1: }@`@L\\\\',
                    'RX COM1: {ABQ#Z',
                    'RX COM1: }A`@D(',
                    'RX COM1: *99P3',
                ],
                [11.8106875, 11.8148875, 11.8185375, 11.8226375, 11.826675],
                [
                    'RX COM1: *99P3',
                    'RX COM1: }@`@LV',
                    'RX COM1: {ABQ]D',
                    'RX COM1: }A`@D,',
                    'RX COM1: *99P3',
                ],
            ),
            (
                IMC3_TSA_LARGE_INITIAL_SAMPLE_OFFSET[0],
                IMC3_TSA_LARGE_INITIAL_SAMPLE_OFFSET[1],
                IMC3_TSA_LARGE_INITIAL_SAMPLE_OFFSET[2],
                [0.005775, 0.0081625, 0.0095, 1.0128375, 1.0166875, 1.0206125, 1.0241, 1.0286375],
                [
                    'RX COM1: }@`AO',
                    'RX COM1: *99P3',
                    'RX COM1: .}@`AR',
                    'RX COM1: *99P3',
                    'RX COM1: }@`AM',
                    'RX COM1: {AN7.',
                    'RX COM1: }A`@]',
                    'RX COM1: *99P3',
                ],
                [91.8053875, 91.81185, 91.81325, 91.8166875, 91.820375],
                [
                    'RX COM1: }A`@[',
                    'RX COM1: *99P3',
                    'RX COM1: }@`AO',
                    'RX COM1: {AN2I',
                    'RX COM1: }A`@Z',
                ],
            ),
        ],
    )
    def test_special_imc3_tsa_samples_match_embedded_regressions(
        self,
        sample_name,
        expected_name,
        expected_length,
        expected_x_first,
        expected_text_first,
        expected_x_last,
        expected_text_last,
    ):
        sample = require_sample(TSA_DIR / sample_name)
        imc = ImcTermite(str(sample).encode())
        channels = imc.get_channels(include_data=True)

        assert len(channels) == 1
        assert channels[0]["name"] == expected_name
        assert channels[0]["channel_type"] == "event"
        assert channels[0]["datatype"] == "10"
        assert len(channels[0]["textdata"]) == expected_length
        assert channels[0]["textdata"][:len(expected_text_first)] == expected_text_first
        assert channels[0]["textdata"][-len(expected_text_last):] == expected_text_last
        assert_exact_allclose(channels[0]["xdata"][:len(expected_x_first)], expected_x_first)
        assert_exact_allclose(channels[0]["xdata"][-len(expected_x_last):], expected_x_last)

    @pytest.mark.parametrize("sample_name", SUPPORTED_TSA_EVENT_SAMPLE_NAMES)
    def test_tsa_get_channel_data_returns_timestamp_and_text(self, sample_name):
        sample = require_sample(TSA_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channel = imc.get_channels(include_data=False)[0]
        data = imc.get_channel_data(channel["uuid"], include_x=True)

        assert list(data.keys()) == ["text", "x"]
        assert_tsa_texts_and_timestamps(sample_name, data["text"], data["x"])

    @pytest.mark.parametrize("sample_name", SUPPORTED_TSA_EVENT_SAMPLE_NAMES)
    def test_tsa_get_channel_events_returns_event_native_shape(self, sample_name):
        sample = require_sample(TSA_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channel = imc.get_channels(include_data=False)[0]
        events = imc.get_channel_events(channel["uuid"])

        assert list(events.keys()) == ["texts", "timestamps"]
        assert len(events["texts"]) == len(events["timestamps"])
        assert_tsa_texts_and_timestamps(sample_name, events["texts"], events["timestamps"])

    def test_get_channel_events_rejects_numeric_channels(self):
        sample_file = require_sample(DATASET_A / "datasetA_1.raw")

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=False)[0]

        with pytest.raises(RuntimeError, match="channel is numeric"):
            imc.get_channel_events(channel["uuid"])

    @pytest.mark.parametrize("sample_name", ["imc2_TsaChannel.dat", "imc3_TsaChannel.dat"])
    def test_tsa_print_channel_writes_timestamp_and_text(self, sample_name, tmp_path):
        sample = require_sample(TSA_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channel = imc.get_channels(include_data=False)[0]
        output_file = tmp_path / f"{sample.stem}.csv"
        imc.print_channel(channel["uuid"], output_file, b','[0])

        rows = list(csv.reader(output_file.read_text().splitlines()))
        assert rows[0] == ["time", "TsaChannel"]
        assert float(rows[2][0]) == 20.0
        assert rows[2][1] == "hello"
        assert float(rows[3][0]) == 40.0
        assert rows[3][1] == "0123456789"

    @pytest.mark.parametrize(
        "sample_name,expected_length",
        SUPPORTED_IMC2_NUMERIC_EVENT_SAMPLES + SUPPORTED_IMC3_NUMERIC_EVENT_SAMPLES,
    )
    def test_imc_numeric_event_metadata_listing(self, sample_name, expected_length):
        sample = require_sample(EVENTS_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channels = imc.get_channels(include_data=False)

        assert len(channels) == 1
        assert channels[0]["channel_type"] == "event"
        assert channels[0]["datatype"] == "7"
        assert channels[0]["group"]["name"] == "Signal"
        assert imc.get_channel_length(channels[0]["uuid"]) == expected_length

    @pytest.mark.parametrize(
        "sample_name",
        ["imc2_event_numeric_varied_metadata.dat", "imc3_event_numeric_varied_metadata.dat"],
    )
    def test_imc_numeric_varied_metadata_event_payloads(self, sample_name):
        sample = require_sample(EVENTS_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channel = imc.get_channels(include_data=False)[0]
        events = imc.get_channel_events(channel["uuid"])

        assert list(events.keys()) == ["events"]
        assert [len(event["y"]) for event in events["events"]] == [300, 37, 1024]
        assert_exact_allclose(
            np.array([event["timestamp"] for event in events["events"]]),
            np.array([1464782400.0, 1464783300.0, 1464784200.0]),
        )
        assert_exact_allclose(
            np.array([event["x"][0] for event in events["events"]]),
            np.array([-0.05, 1.25, -2.0]),
        )
        assert_exact_allclose(
            np.array([event["x"][1] - event["x"][0] for event in events["events"]]),
            np.array([0.001, 0.01, 0.0005]),
        )

    @pytest.mark.parametrize(
        "sample_name",
        ["imc2_event_numeric_varied_metadata.dat", "imc3_event_numeric_varied_metadata.dat"],
    )
    def test_imc_numeric_event_get_channel_data_matches_event_api(self, sample_name):
        sample = require_sample(EVENTS_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channel = imc.get_channels(include_data=False)[0]

        from_data = imc.get_channel_data(channel["uuid"], include_x=True)
        from_events = imc.get_channel_events(channel["uuid"])

        assert list(from_data.keys()) == ["events"]
        assert len(from_data["events"]) == len(from_events["events"])
        for data_event, api_event in zip(from_data["events"], from_events["events"]):
            assert data_event["timestamp"] == api_event["timestamp"]
            assert data_event["xstart"] == api_event["xstart"]
            assert data_event["xstepwidth"] == api_event["xstepwidth"]
            assert_exact_allclose(data_event["x"], api_event["x"])
            assert_exact_allclose(data_event["y"], api_event["y"])

    @pytest.mark.parametrize(
        "sample_name",
        ["imc2_mixed_numeric_and_event_channel.dat", "imc3_mixed_numeric_and_event_channel.dat"],
    )
    def test_imc_mixed_numeric_and_event_channels_stay_distinct(self, sample_name):
        sample = require_sample(EVENTS_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channels = imc.get_channels(include_data=False)

        assert [channel["channel_type"] for channel in channels] == ["numeric", "event"]
        assert [channel["group"]["name"] for channel in channels] == ["Temperature", "Alarm"]

        numeric_data = imc.get_channel_data(channels[0]["uuid"], include_x=True)
        event_data = imc.get_channel_events(channels[1]["uuid"])

        assert list(numeric_data.keys()) == ["start", "y", "x"]
        assert len(event_data["events"]) == 2
        assert [len(event["y"]) for event in event_data["events"]] == [12, 7]

    @pytest.mark.parametrize("sample_name,expected_group,expected_length", SINGLE_NUMERIC_EVENT_EDGE_SAMPLES)
    def test_imc_numeric_single_event_samples_parse_as_events(self, sample_name, expected_group, expected_length):
        sample = require_sample(EVENTS_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channels = imc.get_channels(include_data=False)

        assert len(channels) == 1
        assert channels[0]["channel_type"] == "event"
        assert channels[0]["group"]["name"] == expected_group
        assert imc.get_channel_length(channels[0]["uuid"]) == expected_length

        events = imc.get_channel_events(channels[0]["uuid"])["events"]
        assert len(events) == 1
        assert len(events[0]["y"]) == 1
        assert events[0]["xstart"] == -1.0
        assert events[0]["xstepwidth"] == 0.25
        assert_exact_allclose(events[0]["x"], np.array([-1.0]))

    @pytest.mark.parametrize("format_name", ["imc2", "imc3"])
    def test_numeric_events_use_channel_step_and_event_start(self, format_name):
        sample = require_sample(EVENTS_DIR / f"{format_name}_event_numeric_many_small_events.dat")
        parser = ImcTermite(sample)
        channel, = parser.get_channels_metadata()
        events = parser.get_channel_events(channel.uuid)["events"]

        assert events[0]["xstepwidth"] == 0.002
        assert_exact_allclose(events[0]["x"], np.array([0.1, 0.102, 0.104]))
        assert_exact_allclose(events[1]["x"], np.array([0.2, 0.202, 0.204, 0.206]))

    def test_imc2_numeric_event_preserves_trailing_zero_sample_event(self, tmp_path):
        source = require_sample(EVENTS_DIR / "imc2_event_numeric_single_minimal.dat")
        data = bytearray(source.read_bytes())

        cv_metadata = b"|Cv,1,17,1,0,1,0,1,1,0,0,0;"
        assert data.count(cv_metadata) == 1
        data = data.replace(cv_metadata, b"|Cv,1,17,1,0,1,0,2,1,0,0,0;", 1)

        event_list = b"|CV,1,76,1,1,"
        event_list_start = data.index(event_list)
        payload_start = event_list_start + len(event_list)
        payload_end = data.index(b";", payload_start)
        first_event = bytes(data[payload_start:payload_end])
        assert len(first_event) == 72

        empty_event = bytearray(first_event)
        struct.pack_into("<II", empty_event, 0, 1, 0)
        data[event_list_start:payload_end + 1] = (
            b"|CV,1,148,1,2," + first_event + empty_event + b";"
        )

        sample = tmp_path / "imc2_trailing_empty_event.dat"
        sample.write_bytes(data)
        imc = ImcTermite(sample)
        channel = imc.get_channels(include_data=False)[0]
        events = imc.get_channel_events(channel["uuid"])["events"]
        sample_chunks = list(imc.iter_numeric_event_samples(channel["uuid"], chunk_samples=1))

        assert channel["channel_type"] == "event"
        assert len(events) == imc.get_channel_length(channel["uuid"]) == 2
        assert len(events[0]["y"]) == 1
        assert len(events[1]["x"]) == len(events[1]["y"]) == 0
        assert events[1]["timestamp"] == events[0]["timestamp"]
        assert [chunk["event_index"] for chunk in sample_chunks] == [0, 1]
        assert [chunk["sample_start"] for chunk in sample_chunks] == [0, 0]
        assert [len(chunk["y"]) for chunk in sample_chunks] == [1, 0]
        assert sample_chunks[1]["event_sample_count"] == 0

    @pytest.mark.parametrize("sample_name,expected_groups,expected_event_counts", MULTI_CHANNEL_NUMERIC_EVENT_SAMPLES)
    def test_imc_multiple_numeric_event_channels_stay_separate(self, sample_name, expected_groups, expected_event_counts):
        sample = require_sample(EVENTS_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channels = imc.get_channels(include_data=False)

        assert [channel["channel_type"] for channel in channels] == ["event", "event"]
        assert [channel["group"]["name"] for channel in channels] == expected_groups
        assert [imc.get_channel_length(channel["uuid"]) for channel in channels] == expected_event_counts

        event_lengths = [
            [len(event["y"]) for event in imc.get_channel_events(channel["uuid"])["events"]]
            for channel in channels
        ]
        assert event_lengths == [[16, 9], [11, 7, 13]]

    @pytest.mark.parametrize(
        "sample_name,expected_groups,expected_types,_expected_lengths",
        MIXED_MULTI_EVENT_SAMPLE_CASES,
    )
    def test_imc_mixed_numeric_and_multiple_event_channels_stay_distinct(
        self,
        sample_name,
        expected_groups,
        expected_types,
        _expected_lengths,
    ):
        sample = require_sample(EVENTS_DIR / sample_name)

        imc = ImcTermite(str(sample).encode())
        channels = imc.get_channels(include_data=False)

        assert [channel["channel_type"] for channel in channels] == expected_types
        assert [channel["group"]["name"] for channel in channels] == expected_groups

        numeric_data = imc.get_channel_data(channels[0]["uuid"], include_x=True)
        alarm_events = imc.get_channel_events(channels[1]["uuid"])
        burst_events = imc.get_channel_events(channels[2]["uuid"])

        assert list(numeric_data.keys()) == ["start", "y", "x"]
        assert [len(event["y"]) for event in alarm_events["events"]] == [5, 8]
        assert [len(event["y"]) for event in burst_events["events"]] == [6, 4]


class TestJsonEscaping:
    """Regression tests for JSON metadata escaping."""

    def test_metadata_with_control_characters_stays_valid_json(self, tmp_path):
        reg_file = tmp_path / "json_escape_regression.raw"

        name = b'LINE\nTAB\tQ"'
        comment = b'COMMENT\tWITH\nQUOTE"'
        raw = bytearray()
        raw += TestChannelStateRegression._block("CF", "2,1", version=2)
        raw += TestChannelStateRegression._block("CK", "1,1")
        raw += TestChannelStateRegression._block("CG", "1,1,1")
        raw += TestChannelStateRegression._block("CD", "1E-1,1,1,s,0,0,0")
        raw += TestChannelStateRegression._block("NT", "1,1,2020,0,0,0.0")
        raw += TestChannelStateRegression._block("CC", "1,1")
        raw += TestChannelStateRegression._block("CP", "1,2,4,16,0,0,1,0")
        raw += TestChannelStateRegression._block("Cb", "1,0,1,1,0,4,0,4,1,0.0,0.0")
        raw += TestChannelStateRegression._block(
            "CN",
            b"0,0,0,"
            + str(len(name)).encode("ascii")
            + b"," + name
            + b"," + str(len(comment)).encode("ascii")
            + b"," + comment,
        )
        raw += TestChannelStateRegression._block("CS", b"1," + bytes([1, 0, 2, 0]))
        reg_file.write_bytes(raw)

        channel = ImcTermite(str(reg_file).encode()).get_channels(include_data=False)[0]

        assert channel["group"]["name"] == name.decode("ascii")
        assert channel["group"]["comment"] == comment.decode("ascii")


class TestChannelStateRegression:
    """Regression tests for channel component state handling."""

    def test_packed_channel_x_bounds_preserve_precision_and_interior_extrema(self, imc2_shared_packed_buffer):
        raw = imc2_shared_packed_buffer.read_bytes()
        raw = raw.replace((174668).to_bytes(6, "little"), (100).to_bytes(6, "little"))
        raw = raw.replace((254679).to_bytes(6, "little"), (1000000).to_bytes(6, "little"))
        imc2_shared_packed_buffer.write_bytes(raw)
        parser = ImcTermite(imc2_shared_packed_buffer)
        channel = parser.get_channels(include_data=False)[0]

        bounds = parser.get_channel_x_bounds(channel["uuid"])

        legacy = parser.get_channels(include_data=True)[0]["xdata"]
        assert bounds == (min(legacy), max(legacy))
        assert bounds == (0.00125, 12.5)

    def test_shared_interleaved_component_buffer(self, imc2_shared_packed_buffer):
        parser = ImcTermite(imc2_shared_packed_buffer)
        channel = parser.get_channels(include_data=True)[0]

        assert parser.get_channel_length(channel["uuid"]) == 6
        assert channel["group"]["name"] == "Packed XY"
        assert_exact_allclose(channel["xdata"], [0.183125, 1.1830875, 2.18335, 3.1834875, 4.1831625, 5.1834875])
        assert_exact_allclose(channel["ydata"], [0, 0, 0, 0, 0, 1.71875])

    def test_invalid_packed_buffer_is_rejected(self, imc2_invalid_packed_buffer):
        sample, expected_error = imc2_invalid_packed_buffer
        with pytest.raises(RuntimeError, match=expected_error):
            ImcTermite(sample)

    def test_empty_interleaved_component_buffer_has_no_samples(self, tmp_path):
        # Recorders write empty channels with the interleaved value/timestamp packaging intact.
        raw = self._block("CF", "1", version=2) + self._block("CK", "1,1")
        raw += self._block("CG", "2,2,2")
        raw += self._block("CD", "1,1,1,s,0,0,0,0,2", version=2)
        raw += self._block("NT", "1,1,2020,0,0,0")
        raw += self._block("CC", "1,1")
        raw += self._block("CP", "1,2,4,16,0,6,1,6")
        raw += self._block("CR", "1,0.0625,0,1,1,V")
        raw += self._block("CN", "0,0,0,6,Signal,0,")
        raw += self._block("CC", "2,1")
        raw += self._block("CP", "1,6,13,48,0,0,1,2")
        raw += self._block("CR", "1,0.0000125,0,1,1,s")
        raw += self._block("Cb", "1,0,1,1,0,0,0,0,1,0,0,")
        raw += self._block("CS", b"1,")
        sample = tmp_path / "empty_interleaved.dat"
        sample.write_bytes(raw)

        parser = ImcTermite(sample)
        channel = parser.get_channels(include_data=True)[0]

        assert parser.get_channel_length(channel["uuid"]) == 0
        assert channel["xdata"] == []
        assert channel["ydata"] == []
        assert list(parser.iter_channel_numpy(channel["uuid"])) == []

    def test_imc2_digital_word_preserves_named_bits(self, tmp_path):
        raw = self._block("CF", "1", version=2) + self._block("CK", "1,1")
        raw += self._block("CG", "1,1,1")
        raw += self._block("CD", "1,1,1,s,0,0,0")
        raw += self._block("CC", "1,2")
        raw += self._block("CP", "1,2,11,16,0,0,1,0")
        raw += self._block("CN", "0,0,1,5,Ready,3,low")
        raw += self._block("CN", "0,0,16,4,Busy,4,high")
        raw += self._block("Cb", "1,0,1,1,0,8,0,8,1,0,0,")
        raw += self._block("CS", b"1," + struct.pack("<4H", 0, 1, 32768, 32769))
        sample = tmp_path / "digital_word.dat"
        sample.write_bytes(raw)

        parser = ImcTermite(sample)
        channel, = parser.get_channels_metadata()
        assert [(bit.index, bit.name, bit.comment) for bit in channel.digital_bits] == [
            (1, "Ready", "low"), (16, "Busy", "high"),
        ]
        assert parser.get_channel_metadata(channel.uuid).digital_bits == channel.digital_bits
        assert parser.get_channels(False)[0]["name"] == "Busy"
        words = parser.get_channel_data(channel.uuid, mode="raw")["y"]
        np.testing.assert_array_equal(words, [0, 1, 32768, 32769])

    def test_missing_channel_trigger_preserves_event_timestamps(self, tmp_path):
        raw = self._block("CF", "1", version=2) + self._block("CK", "1,1")
        raw += self._block("CG", "1,1,1")
        raw += self._block("CD", "0.5,1,1,s,0,0,0")
        raw += self._block("CC", "1,2")
        raw += self._block("CP", "1,2,4,16,0,0,1,0")
        raw += self._block("Cb", "1,0,1,1,0,4,0,4,1,0,0,")
        raw += self._block("Cv", "1,0,1,0,2,1,2,0,0")
        raw += self._block("CN", "0,0,0,6,Signal,0,")
        raw += self._block("CS", b"1," + struct.pack("<2h", 1, 2))
        events = b"".join(struct.pack("<IId7d", i, 1, t, *([0.0] * 7))
                          for i, t in enumerate([120.5, 245.25]))
        raw += self._block("CV", b"1,2," + events)
        sample = tmp_path / "missing_trigger_time.dat"
        sample.write_bytes(raw)

        parser = ImcTermite(sample)
        metadata = parser.get_channels_metadata()[0]
        assert metadata.trigger_time is None
        assert metadata.absolute_trigger_time is None
        assert parser.get_channels(False)[0]["trigger-time"] == ""
        events = parser.get_channel_events(metadata.uuid)["events"]
        assert [event["timestamp"] for event in events] == [120.5, 245.25]

    def test_fractional_component_add_time_is_preserved(self, tmp_path):
        source = require_sample(DATASET_A / "datasetA_1.raw")
        raw = source.read_bytes()
        cb_start = raw.index(b"|Cb,")
        cb_end = raw.index(b";", cb_start) + 1
        _, version, _, payload_and_end = raw[cb_start:cb_end].split(b",", 3)
        payload = payload_and_end[:-1].split(b",")
        assert payload[-1] == b""
        payload[-2] = b"1241805184.687"
        payload_bytes = b",".join(payload)
        cb = b"|Cb," + version + b"," + str(len(payload_bytes)).encode() + b"," + payload_bytes + b";"
        raw = raw[:cb_start] + cb + raw[cb_end:]
        sample = tmp_path / "fractional_add_time.raw"
        sample.write_bytes(raw)

        metadata = ImcTermite(sample).get_channels_metadata()[0]

        assert metadata.absolute_trigger_time == pytest.approx(1241805184.687, abs=1e-9)

    def test_xy_absolute_trigger_includes_fractional_buffer_time(self, tmp_path):
        sample = self._xy_sample(tmp_path, [0.0, 1.0], [1.0, 2.0])
        raw = sample.read_bytes()
        raw = raw.replace(
            self._block("NT", "1,1,2020,0,0,0"),
            self._block("NT", "1,1,2020,0,0,0.75"),
        )
        buffers = (
            ("1,0,1,1,0,16,0,16,1,0,0,", "1,0,1,1,0,16,0,16,1,0,86400.5,"),
            ("1,0,2,1,16,16,0,16,1,0,0,", "1,0,2,1,16,16,0,16,1,0,86400.5,"),
        )
        for original, updated in buffers:
            raw = raw.replace(self._block("Cb", original), self._block("Cb", updated))
        sample.write_bytes(raw)

        metadata = ImcTermite(sample).get_channels_metadata()[0]

        assert metadata.trigger_time == pytest.approx(1262304000.75)
        assert metadata.absolute_trigger_time == pytest.approx(1262390401.25)

    @staticmethod
    def _block(key: str, payload, version: int = 1) -> bytes:
        if isinstance(payload, str):
            payload_bytes = payload.encode("ascii")
        else:
            payload_bytes = payload
        return (
            b"|"
            + key.encode("ascii")
            + b","
            + str(version).encode("ascii")
            + b","
            + str(len(payload_bytes)).encode("ascii")
            + b","
            + payload_bytes
            + b";"
        )

    def _xy_sample(self, tmp_path, xvalues, yvalues):
        xbytes = struct.pack(f"<{len(xvalues)}d", *xvalues)
        ybytes = struct.pack(f"<{len(yvalues)}d", *yvalues)
        raw = self._block("CF", "1", version=2) + self._block("CK", "1,1")
        raw += self._block("CG", "2,2,2")
        raw += self._block("CD", "1,1,1,s,0,0,0,0,2", version=2)
        raw += self._block("NT", "1,1,2020,0,0,0")
        raw += self._block("CC", "1,1")
        raw += self._block("CP", "1,8,8,64,0,0,1,0")
        raw += self._block("CR", "1,1,0,1,1,V")
        raw += self._block("CN", "0,0,0,6,Signal,0,")
        raw += self._block("Cb", f"1,0,1,1,0,{len(ybytes)},0,{len(ybytes)},1,0,0,")
        raw += self._block("CC", "2,1")
        raw += self._block("CP", "2,8,8,64,0,0,1,0")
        raw += self._block("CR", "1,1,0,1,1,s")
        raw += self._block("Cb", f"1,0,2,1,{len(ybytes)},{len(xbytes)},0,{len(xbytes)},1,0,0,")
        raw += self._block("CS", b"1," + ybytes + xbytes)
        sample = tmp_path / "axis_bounds.dat"
        sample.write_bytes(raw)
        return sample

    @pytest.mark.parametrize(
        "xvalues",
        [
            [],
            [0.0000004996, 0.0000005004],
            [1.0] * 65536 + [-3.1250000004, 2.1250000004, 1.0],
        ],
        ids=["empty", "rounding-at-microsecond-boundary", "multiple-chunks"],
    )
    def test_channel_x_bounds_empty_precision_and_chunk_boundaries(self, tmp_path, xvalues):
        parser = ImcTermite(self._xy_sample(tmp_path, xvalues, [0.0] * len(xvalues)))
        channel = parser.get_channels(include_data=False)[0]

        bounds = parser.get_channel_x_bounds(channel["uuid"])

        legacy = parser.get_channels(include_data=True)[0]["xdata"]
        assert bounds == ((min(legacy), max(legacy)) if legacy else None)

    @pytest.mark.parametrize("nonfinite_axis", ["x", "y"])
    def test_channel_x_bounds_reject_nonfinite_payloads(self, tmp_path, nonfinite_axis):
        values = {"x": [1.0, 2.0], "y": [3.0, 4.0]}
        values[nonfinite_axis][1] = float("nan")
        parser = ImcTermite(self._xy_sample(tmp_path, values["x"], values["y"]))
        channel = parser.get_channels(include_data=False)[0]

        with pytest.raises(ValueError):
            parser.get_channels(include_data=True)
        with pytest.raises(ValueError, match="non-finite"):
            parser.get_channel_x_bounds(channel["uuid"])

    def test_component_state_is_reset_between_channels(self, tmp_path):
        reg_file = tmp_path / "channel_state_regression.dat"

        raw = bytearray()
        raw += self._block("CF", "2,1", version=2)
        raw += self._block("CK", "1,1")

        raw += self._block("CG", "1,3,2")
        raw += self._block("CD", "5E-2,1,1,s,0,0,0")
        raw += self._block("NT", "1,1,2020,0,0,0.0")
        raw += self._block("CC", "1,1")
        raw += self._block("CP", "1,2,4,16,0,0,1,0")
        raw += self._block("Cb", "1,0,1,1,0,4,0,4,1,0.0,0.0")
        raw += self._block("CC", "2,1")
        raw += self._block("CP", "2,2,4,16,0,0,1,0")
        raw += self._block("Cb", "1,0,2,1,4,4,0,4,1,0.0,0.0")
        raw += self._block("CN", "0,0,0,6,CHAN_A,1,A")
        raw += self._block("CS", b"1," + bytes([1, 0, 2, 0, 11, 0, 12, 0]))

        raw += self._block("CG", "1,1,1")
        raw += self._block("CD", "1E-1,1,1,s,0,0,0")
        raw += self._block("NT", "1,1,2020,0,0,0.0")
        raw += self._block("CC", "1,1")
        raw += self._block("CP", "1,2,4,16,0,0,1,0")
        raw += self._block("Cb", "1,0,1,1,0,6,0,6,1,0.0,0.0")
        raw += self._block("CN", "0,0,0,6,CHAN_B,1,B")
        raw += self._block("CS", b"1," + bytes([21, 0, 22, 0, 23, 0]))

        reg_file.write_bytes(raw)

        imc = ImcTermite(str(reg_file).encode())
        channels = {
            channel["group"]["name"]: channel
            for channel in imc.get_channels(include_data=False)
        }

        def count_rows(uuid: str) -> int:
            total = 0
            for chunk in imc.iter_channel_numpy(
                uuid.encode("utf-8"),
                include_x=True,
                chunk_rows=1024,
                mode="scaled",
            ):
                assert len(chunk["x"]) == len(chunk["y"])
                total += len(chunk["y"])
            return total

        assert len(channels) == 2
        assert count_rows(channels["CHAN_A"]["uuid"]) == 2
        assert count_rows(channels["CHAN_B"]["uuid"]) == 3

class TestChunkedNumpy:
    """Test chunked NumPy API"""

    def test_chunked_iteration_all_samples(self):
        """Verify chunked iteration against get_channels for all samples"""
        
        # Get all .raw and .dat files recursively
        raw_files = iter_sample_files()
        
        for raw_file in raw_files:
            # print(f"Testing {raw_file.name}")
            try:
                imc = ImcTermite(str(raw_file).encode())
                
                # Get reference data
                channels_ref = imc.get_channels(include_data=True)
                
                for ch_ref in channels_ref:
                    uuid = ch_ref['uuid'].encode('utf-8')
                    if 'textdata' in ch_ref:
                        with pytest.raises(RuntimeError, match="event channel streaming"):
                            list(imc.iter_channel_numpy(uuid, include_x=True, chunk_rows=100, mode="scaled"))
                        continue
                    if 'events' in ch_ref:
                        with pytest.raises(RuntimeError, match="event channel streaming"):
                            list(imc.iter_channel_numpy(uuid, include_x=True, chunk_rows=100, mode="scaled"))

                        streamed_chunks = list(imc.iter_channel_events(uuid, chunk_rows=100))
                        streamed_events = [event for chunk in streamed_chunks for event in chunk['events']]

                        assert len(streamed_events) == len(ch_ref['events']), f"Event count mismatch in {raw_file.name} channel {uuid}"
                        for streamed_event, ref_event in zip(streamed_events, ch_ref['events']):
                            assert streamed_event['timestamp'] == ref_event['timestamp'], f"Event timestamp mismatch in {raw_file.name} channel {uuid}"
                            assert streamed_event['xstart'] == ref_event['xstart'], f"Event xstart mismatch in {raw_file.name} channel {uuid}"
                            assert streamed_event['xstepwidth'] == ref_event['xstepwidth'], f"Event xstepwidth mismatch in {raw_file.name} channel {uuid}"
                            assert np.allclose(streamed_event['x'], ref_event['xdata'], equal_nan=True), f"Event x data mismatch in {raw_file.name} channel {uuid}"
                            assert np.allclose(streamed_event['y'], ref_event['ydata'], equal_nan=True), f"Event y data mismatch in {raw_file.name} channel {uuid}"
                        continue
                    
                    # Test with include_x=True
                    y_chunks = []
                    x_chunks = []
                    
                    # Use a small chunk size to ensure we test chunking logic even on small files
                    # Some files might be very small, so 100 is a good stress test
                    for chunk in imc.iter_channel_numpy(uuid, include_x=True, chunk_rows=100, mode="scaled"):
                        y_chunks.append(chunk['y'])
                        x_chunks.append(chunk['x'])
                    
                    if not y_chunks:
                        assert len(ch_ref['ydata']) == 0
                        continue
                        
                    y_full = np.concatenate(y_chunks)
                    x_full = np.concatenate(x_chunks)
                    
                    # Compare with reference
                    # Note: get_channels returns lists of floats. 
                    # We compare them with numpy arrays.
                    
                    # Check lengths first
                    assert len(y_full) == len(ch_ref['ydata']), f"Length mismatch in {raw_file.name} channel {uuid}"
                    
                    # Check values
                    assert np.allclose(y_full, ch_ref['ydata'], equal_nan=True), f"Y data mismatch in {raw_file.name} channel {uuid}"
                    assert np.allclose(x_full, ch_ref['xdata'], equal_nan=True), f"X data mismatch in {raw_file.name} channel {uuid}"
                    
                    # Test with include_x=False
                    y_chunks_nox = []
                    for chunk in imc.iter_channel_numpy(uuid, include_x=False, chunk_rows=100, mode="scaled"):
                        y_chunks_nox.append(chunk['y'])
                        assert 'x' not in chunk
                    
                    if y_chunks_nox:
                        y_full_nox = np.concatenate(y_chunks_nox)
                        assert np.allclose(y_full_nox, ch_ref['ydata'], equal_nan=True), f"Y data mismatch (no x) in {raw_file.name} channel {uuid}"

                    # Test raw mode (basic check that it runs and returns correct length)
                    # We can't easily verify values without reimplementing the scaling logic,
                    # but we can check that it returns something valid.
                    y_chunks_raw = []
                    for chunk in imc.iter_channel_numpy(uuid, include_x=False, chunk_rows=100, mode="raw"):
                        y_chunks_raw.append(chunk['y'])
                        # Check that dtype is not float64 unless it really is float data
                        # Most samples are likely int16 or similar
                        # print(f"Raw dtype: {chunk['y'].dtype}")
                    
                    if y_chunks_raw:
                        y_full_raw = np.concatenate(y_chunks_raw)
                        assert len(y_full_raw) == len(ch_ref['ydata']), f"Raw length mismatch in {raw_file.name} channel {uuid}"

            
            except Exception as e:
                pytest.fail(f"Failed processing {raw_file.name}: {str(e)}")

    def test_datatype11_scaled_matches_raw(self):
        """Datatype 11 (digital) must not apply CR scaling in scaled mode."""
        raw_files = iter_sample_files()

        checked = 0
        for raw_file in raw_files:
            imc = ImcTermite(str(raw_file).encode())
            channels = imc.get_channels(include_data=False)

            for channel in channels:
                if str(channel.get('datatype')) != '11':
                    continue

                uuid = channel['uuid'].encode('utf-8')

                raw_chunks = list(imc.iter_channel_numpy(uuid, include_x=False, chunk_rows=256, mode="raw"))
                scaled_chunks = list(imc.iter_channel_numpy(uuid, include_x=False, chunk_rows=256, mode="scaled"))

                if not raw_chunks:
                    continue

                assert_scaled_chunks_match_raw_transform(channel, raw_chunks, scaled_chunks)
                checked += 1

        if checked == 0:
            pytest.skip("No datatype 11 channels found in bundled sample files")

    @pytest.mark.parametrize("file_path,channel_index", RAW_SCALED_INVARIANT_CHANNEL_CASES)
    def test_nondigital_scaled_matches_raw_with_metadata_transform(self, file_path, channel_index):
        """Curated numeric channels should keep scaled = raw * factor + offset behavior across streamed chunks."""
        sample_file = require_sample(SAMPLES_DIR / file_path)

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=False)[channel_index]

        datatype = str(channel.get('datatype'))
        assert datatype not in {'10', '11'}

        uuid = channel['uuid'].encode('utf-8')
        raw_chunks = list(imc.iter_channel_numpy(uuid, include_x=False, chunk_rows=257, mode="raw"))
        scaled_chunks = list(imc.iter_channel_numpy(uuid, include_x=False, chunk_rows=257, mode="scaled"))

        assert raw_chunks
        assert_scaled_chunks_match_raw_transform(channel, raw_chunks, scaled_chunks)
    

class TestCSVOutput:
    """Test CSV file generation"""
    
    @pytest.fixture
    def imc_instance(self):
        """Create IMC instance"""
        sample_file = require_sample(DATASET_A / "datasetA_1.raw")
        return ImcTermite(str(sample_file).encode())
    
    def test_print_channel_to_csv(self, imc_instance, tmp_path):
        """Should create CSV file for single channel"""
        output_file = tmp_path / "test_channel.csv"
        
        channels = imc_instance.get_channels(include_data=False)
        if len(channels) == 0:
            pytest.skip("No channels in sample file")
        
        channel_uuid = channels[0]['uuid']
        imc_instance.print_channel(channel_uuid.encode(), str(output_file).encode(), b','[0])
        
        assert output_file.exists()
        assert output_file.stat().st_size > 0
    
    def test_csv_format_valid(self, imc_instance, tmp_path):
        """Generated CSV should be valid"""
        output_file = tmp_path / "test_channel.csv"
        
        channels = imc_instance.get_channels(include_data=False)
        if len(channels) == 0:
            pytest.skip("No channels in sample file")
        
        channel_uuid = channels[0]['uuid']
        imc_instance.print_channel(channel_uuid.encode(), str(output_file).encode(), b','[0])
        
        # Read and validate CSV
        with open(output_file, 'r') as f:
            reader = csv.reader(f)
            rows = list(reader)
            
            assert len(rows) > 1, "CSV should have header and data"
            assert len(rows[0]) == 2, "CSV should have 2 columns"
            
            # Check second row is numeric (first row is header with units)
            if len(rows) > 1:
                data_row = rows[1]
                try:
                    float(data_row[0])  # Should not raise
                    float(data_row[1])  # Should not raise
                except ValueError:
                    # Maybe first row is header, try second data row
                    if len(rows) > 2:
                        data_row = rows[2]
                        float(data_row[0])
                        float(data_row[1])
    
    def test_print_all_channels(self, imc_instance, tmp_path):
        """Should create CSV files for all channels"""
        output_dir = tmp_path / "all_channels"
        output_dir.mkdir()
        
        imc_instance.print_channels(str(output_dir).encode(), b','[0])
        
        csv_files = list(output_dir.glob("*.csv"))
        assert len(csv_files) > 0, "Should generate at least one CSV file"


class TestMultipleFiles:
    """Test processing multiple sample files"""

    def test_basic_sample_manifest_covers_all_supported_files(self):
        supported_files = {
            sample_file.relative_to(SAMPLES_DIR).as_posix() for sample_file in iter_sample_files()
        }
        assert set(BASIC_SAMPLE_INFO_CASES) == supported_files
    
    def test_process_all_sample_files(self):
        """Should process all .raw and .dat files in samples directory (metadata only)"""
        files_to_test = iter_sample_files()
        
        successful = 0
        failed = []
        for sample_file in files_to_test:
            try:
                imc = ImcTermite(str(sample_file).encode())
                channels = imc.get_channels(include_data=False)
                relative_path = sample_file.relative_to(SAMPLES_DIR).as_posix()
                expected = BASIC_SAMPLE_INFO_CASES[relative_path]
                assert_basic_sample_info(channels, expected)
                if len(channels) > 0:
                    successful += 1
            except Exception as e:
                failed.append(f"{sample_file.relative_to(SAMPLES_DIR)}: {e}")
        
        assert len(failed) == 0, f"Failed to process {len(failed)}/{len(files_to_test)} files: {failed}"
        assert successful == len(files_to_test), f"Only {successful}/{len(files_to_test)} files had channels"
    
    def test_extract_all_sample_files_with_data(self):
        """Should fully extract all .raw and .dat files with data"""
        files_to_test = iter_sample_files()
        
        successful = 0
        failed = []
        for sample_file in files_to_test:
            try:
                imc = ImcTermite(str(sample_file).encode())
                channels = imc.get_channels(include_data=True)
                
                # Verify we got data
                if len(channels) > 0:
                    # Check that at least one channel has actual data (xdata or ydata)
                    has_data = False
                    for channel in channels:
                        if ('xdata' in channel and len(channel['xdata']) > 0) or \
                                    ('ydata' in channel and len(channel['ydata']) > 0) or \
                                    ('events' in channel and len(channel['events']) > 0) or \
                                    ('textdata' in channel and len(channel['textdata']) > 0):
                            has_data = True
                            break
                    
                    if has_data:
                        successful += 1
                    else:
                        failed.append(f"{sample_file.relative_to(SAMPLES_DIR)}: no data in channels")
                else:
                    failed.append(f"{sample_file.relative_to(SAMPLES_DIR)}: no channels found")
            except Exception as e:
                failed.append(f"{sample_file.relative_to(SAMPLES_DIR)}: {e}")
        
        assert len(failed) == 0, f"Failed to extract data from {len(failed)}/{len(files_to_test)} files: {failed}"
        assert successful == len(files_to_test), f"Only {successful}/{len(files_to_test)} files extracted with data"
    
    def test_reload_different_file(self):
        """Should be able to load different files sequentially"""
        file1 = require_sample(DATASET_A / "datasetA_1.raw")
        file2 = require_sample(DATASET_A / "datasetA_2.raw")
        
        # Load first file
        imc1 = ImcTermite(str(file1).encode())
        channels1 = imc1.get_channels(include_data=False)
        
        # Load second file
        imc2 = ImcTermite(str(file2).encode())
        channels2 = imc2.get_channels(include_data=False)
        
        # Both should work
        assert len(channels1) > 0
        assert len(channels2) > 0


class TestDataRegression:
    """Test specific known values to catch parsing regressions"""
    
    @pytest.mark.parametrize("file_path,expected", KNOWN_VALUE_CASES)
    def test_known_values(self, file_path, expected):
        """Verify known values from sample files to catch parsing regressions"""
        sample_file = require_sample(SAMPLES_DIR / file_path)
        
        imc = ImcTermite(str(sample_file).encode())
        channels = imc.get_channels(include_data=True)
        
        # Check number of channels
        assert len(channels) == expected['num_channels'], \
            f"Should have {expected['num_channels']} channel(s)"
        
        ch = channels[0]
        
        # Verify data length
        ydata = ch.get('ydata', [])
        assert len(ydata) == expected['data_length'], \
            f"Should have {expected['data_length']} data points"
        
        # Verify metadata if specified
        if 'yunit' in expected:
            assert ch.get('yunit') == expected['yunit'], \
                f"Unit should be {expected['yunit']}"
        
        if 'xstepwidth' in expected:
            assert_exact_float_equal(
                ch.get('xstepwidth'),
                expected['xstepwidth'],
                f"X step width should be {expected['xstepwidth']}",
            )
        
        if 'xoffset' in expected:
            assert_exact_float_equal(
                ch.get('xoffset'),
                expected['xoffset'],
                f"X offset should be {expected['xoffset']}",
            )
        
        # Verify ydata first values
        tolerance = REGRESSION_VALUE_ATOL
        for i, expected_val in enumerate(expected['ydata_first']):
            if isinstance(expected_val, float):
                assert abs(ydata[i] - expected_val) < tolerance, \
                    f"ydata[{i}] should be {expected_val}"
            else:
                assert ydata[i] == expected_val, \
                    f"ydata[{i}] should be {expected_val}"
        
        # Verify ydata last values
        for i, expected_val in enumerate(expected['ydata_last']):
            idx = -(len(expected['ydata_last']) - i)
            if isinstance(expected_val, float):
                assert abs(ydata[idx] - expected_val) < tolerance, \
                    f"ydata[{idx}] should be {expected_val}"
            else:
                assert ydata[idx] == expected_val, \
                    f"ydata[{idx}] should be {expected_val}"
        
        # Verify xdata if specified
        if 'xdata_first' in expected:
            xdata = ch.get('xdata', [])
            for i, expected_val in enumerate(expected['xdata_first']):
                assert abs(xdata[i] - expected_val) < tolerance, \
                    f"xdata[{i}] should be {expected_val}"
        
        if 'xdata_last' in expected:
            xdata = ch.get('xdata', [])
            for i, expected_val in enumerate(expected['xdata_last']):
                idx = -(len(expected['xdata_last']) - i)
                assert abs(xdata[idx] - expected_val) < tolerance, \
                    f"xdata[{idx}] should be {expected_val}"

    @pytest.mark.parametrize("file_path,channel_index,expected", KNOWN_CHANNEL_VALUE_CASES)
    def test_known_channel_values(self, file_path, channel_index, expected):
        sample_file = require_sample(SAMPLES_DIR / file_path)

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=True)[channel_index]

        assert channel.get("name") == expected["name"]
        assert channel.get("datatype") == expected["datatype"]
        assert len(channel.get("ydata", [])) == expected["data_length"]

        assert_regression_series_prefix(channel["xdata"], expected["xdata_first"])
        assert_regression_series_suffix(channel["xdata"], expected["xdata_last"])
        assert_regression_series_prefix(channel["ydata"], expected["ydata_first"])
        assert_regression_series_suffix(channel["ydata"], expected["ydata_last"])

    @pytest.mark.parametrize("file_path,channel_index", UNIFORM_X_INVARIANT_CHANNEL_CASES)
    def test_uniform_numeric_xdata_matches_metadata_reconstruction(self, file_path, channel_index):
        sample_file = require_sample(SAMPLES_DIR / file_path)

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=True)[channel_index]
        indices = sorted({0, 1, 2, len(channel["xdata"]) // 2, len(channel["xdata"]) - 1})

        assert_uniform_numeric_x_axis(channel, channel["xdata"], indices)

    @pytest.mark.parametrize("file_path,channel_index", RAW_SCALED_INVARIANT_CHANNEL_CASES)
    def test_numeric_scaled_values_match_raw_values_and_metadata_transform(self, file_path, channel_index):
        sample_file = require_sample(SAMPLES_DIR / file_path)

        imc = ImcTermite(str(sample_file).encode())
        channel = imc.get_channels(include_data=False)[channel_index]
        scaled = imc.get_channel_data(channel["uuid"], include_x=False, mode="scaled")
        raw = imc.get_channel_data(channel["uuid"], include_x=False, mode="raw")
        indices = sorted({0, 1, 2, len(scaled["y"]) // 2, len(scaled["y"]) - 1})

        assert_numeric_scaled_matches_raw(channel, scaled["y"], raw["y"], indices)


class TestErrorHandling:
    """Test error conditions"""
    
    def test_nonexistent_file(self):
        """Should raise error for nonexistent file"""
        with pytest.raises(Exception):
            ImcTermite(b"/nonexistent/file.raw")
    
    def test_invalid_channel_name(self):
        """Should handle invalid channel name gracefully"""
        sample_file = require_sample(DATASET_A / "datasetA_1.raw")
        
        imc = ImcTermite(str(sample_file).encode())

        with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
            output_file = f.name

        try:
            with pytest.raises(RuntimeError, match="channel does not exist:NONEXISTENT_CHANNEL_UUID"):
                imc.print_channel(b"NONEXISTENT_CHANNEL_UUID", output_file.encode(), b','[0])
        finally:
            if os.path.exists(output_file):
                os.unlink(output_file)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
