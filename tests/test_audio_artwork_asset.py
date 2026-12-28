def test_placeholder_artwork_is_shipped_next_to_its_module():
    from custom_components.loxone.controls.audio_zone_v2.artwork import music_placeholder
    data, mime = music_placeholder()
    assert mime == "image/png" and data[:8] == b"\x89PNG\r\n\x1a\n"
