"""Validate the accepted replays, then freeze the M14 supervisor run inputs."""

import hashlib
import json
from itertools import accumulate
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "m14-work"
M13 = ROOT / "m13-work"
INTEGRATION = WORK / "integration"
EVIDENCE = WORK / "play/official-region9"
START = M13 / "official-chain/official-region8-replay/end.bin"
START_SHA = "d3cc72788587cfb81f4be28e496086173554277ad29eaaf9bb76c2ce149b44d4"
ACTIONS = WORK / "official-chain/official-region9-actions.json"
M13_PLAN = M13 / "integration/outer-plan.json"
M13_FREEZE = M13 / "integration/outer-freeze.json"
M13_PERF = M13 / "results/m13-region8-20261125T123943157118766Z/perf/comparison.json"
M13_HANDOVER = M13 / "official-chain/official-region8-replay/end.bin"
FRAMES_PER_SAMPLE = 1792

# Action numbers in the accepted one-based browser log.
CONTACTS = {'01-15': 0,
 '01-16': 40,
 '01-12': 66,
 '01-11': 80,
 '01-10': 119,
 '01-04': 135,
 '01-03': 180,
 '01-08': 262,
 '01-0d': 300,
 '01-09': 376,
 '01-1a': 600,
 '01-1e': 750,
 '01-1f': 790,
 '01-23': 810}
CLIPS = [('Palace audience', 48, 52, {'01-16'}),
 ('Residence gift 09', 312, 320, {'01-0d'}),
 ('Trade 09 for 0a', 393, 397, {'01-09'}),
 ('Trade 0a for 0b', 609, 614, {'01-1a'}),
 ('Mountain gate approach', 741, 747, {'01-1e'}),
 ('Village streets', 785, 792, {'01-1f'}),
 ('Merchant arrival and settled endpoint', 800, 810, {'01-23'})]
APPROACHES = {'01-16': 'initial',
 '01-09': 'action-0350',
 '01-1a': 'action-0550',
 '01-1e': 'action-0737',
 '01-1f': 'action-0750',
 '01-23': 'action-0800'}
ENDPOINT = dict(frame=30368,map="01-23",entry=0,cell=[5,3],story=26,bank=5,mode=0,
                dialogue=0,facing=2,script=0,banner=0,settled=True,
                DAA=["e6","52","be","33"], D2AC=["10","01"], D284=["06","01","07","01"],
                party=["02","17","24","6a","03"], hp=[0,0,4,27,34])

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relative(path):
    return Path(path).relative_to(ROOT).as_posix()


def publish(name, data):
    target = INTEGRATION / name
    pending = target.with_suffix(".partial")
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(target)


def frame_count(actions):
    return sum(action[1] + action[2] for action in actions)


def endpoint_flags(path, observation):
    save = path.read_bytes()
    high = lambda address: 199440 + address - 0xff80
    work = lambda address: 147568 + address - 0xc000
    word = lambda address: int.from_bytes(save[high(address):high(address) + 2],
                                           "little", signed=True)
    x, y = observation["camera"]
    py, px, _, facing, *_ = observation["player"]
    return {**{k: observation[k] for k in ("frame", "map", "story", "bank", "mode", "dialogue")},
            "entry": save[high(0xff9c)], "facing": facing, "script": save[high(0xffd6)],
            "cell": [2*x + (word(0xffae) + px - 8)/16, 2*y + (word(0xffb0) + py - 16)/16],
            "daa": list(save[work(0xdaa1):work(0xdaa1) + 2]),
            "d284": list(save[work(0xd284):work(0xd284) + 2])}


def validate_replay(spec, action_count, total_frames, record_count, pinned):
    source, actions_file, result_file, frames_file = (
        ROOT / spec[key] for key in ("source", "actions", "result", "frames")
    )
    evidence = result_file.parent
    actions = read(actions_file)
    result = read(result_file)
    action_files = [evidence / name for name in ("actions.json", "planned-actions.json")]
    saves = []
    assert result["status"] == "COMPLETE" and not result["errors"]
    assert sha(source) == result["sourceSHA256"]
    assert len(actions) == action_count and frame_count(actions) == total_frames
    assert all(actions == read(file) for file in action_files)
    ends = list(accumulate((hold + wait for _, hold, wait in actions), initial=0))
    assert all(a < b for a, b in zip(ends, ends[1:]))
    with frames_file.open(encoding="utf-8") as log:
        observations = [row for line in log if (row := json.loads(line))["type"] == "frame"]
    assert len(observations) == total_frames
    base = spec["indexBase"]
    for i, (start, end) in enumerate(zip(ends, ends[1:])):
        for frame, row in enumerate(observations[start:end], start + 1):
            assert (row["frame"], row["index"]) == (frame, i + base)
    records = result["records"]
    assert len(records) == record_count
    assert len({r["frame"] for r in records}) == len(records)
    assert result["end"] == records[-1]
    assert result["initial"]["frame"] == 0
    initial_save = evidence / "initial.bin"
    assert sha(initial_save) == result["initial"]["stateSHA256"]
    saves.append(initial_save)
    for record in records:
        name, index, frame = (record[key] for key in ("name", "index", "frame"))
        save = evidence / (name + ".bin")
        assert sha(save) == record["stateSHA256"], save
        saves.append(save)
        if name == "initial":
            assert frame == 0 and record == result["initial"]
            continue
        i = index - base
        assert actions[i] == record.get("action", actions[i])
        if name.startswith("frame-"):
            assert base == 1 and ends[i] < frame <= ends[i + 1]
            assert name == f"frame-{frame:06d}"
        else:
            assert frame == ends[i + 1]
        observed = observations[frame - 1]
        for key in ("map", "story", "ticks", "mode", "bank", "dialogue", "player", "camera", "scroll",
                    "entry", "cell", "facing", "script", "banner", "settled", "DAA", "D2AC", "D284", "party", "hp"):
            if key not in observed:
                continue
            assert record[key] == observed[key], (name, key)
    pinned.update([source, actions_file, result_file, frames_file, *action_files, *saves])
    if (start_copy := evidence / "start.bin").is_file():
        assert sha(start_copy) == sha(source)
        pinned.add(start_copy)
    return actions, ends, observations, result


def preview_clips(ends, observations):
    assert all(last < first for (_, _, last, _), (_, first, _, _) in zip(CLIPS, CLIPS[1:]))
    assert CLIPS[-1][2] == len(ends) - 1
    clips = []
    for name, first, last, maps in CLIPS:
        start, end = ends[first - 1], ends[last]
        rows = observations[start:end]
        assert maps <= {row["map"] for row in rows}, name
        assert all(row["mode"] == 0 and row["bank"] not in (0x2b, 0x2c, 0x2d, 0x2e)
                   for row in rows), name
        clips.append(dict(name=name, first=first - 1, last=last - 1, nativeFrames=end - start,
                          startFrame=start, endFrame=end, expectedMaps=sorted(maps)))
    return clips


def supplemental_checkpoint(name, ends, observations):
    digest, official_frame = {
        "action-0737": ("1c4ac4770982e41c85d2c4064814d4f6a962db2cc035dbb4e6d9713e4dc6ceea", 28088),
    }[name]
    row = observations[official_frame - 1]
    index, frame = row["index"], row["frame"]
    assert name == f"action-{index:04d}" and frame == official_frame == ends[index], name
    save = (EVIDENCE / (name + ".bin")).read_bytes()
    assert hashlib.sha256(save).hexdigest() == digest, name

    def byte(address):
        return save[199440 + address - 0xff80 if address >= 0xff80 else 147568 + address - 0xc000]

    def word(address, signed=False):
        return int.from_bytes(bytes((byte(address), byte(address + 1))), "little", signed=signed)

    def hex_bytes(address, size):
        return [f"{byte(address + offset):02x}" for offset in range(size)]

    slots = [address for address in range(0xd200, 0xd200 + 6 * 22, 22) if byte(address)]
    cell = [2 * byte(0xff96) + (word(0xffae, True) + byte(0xcd01) - 8) / 16,
            2 * byte(0xff97) + (word(0xffb0, True) + byte(0xcd00) - 16) / 16]
    state = dict(map="-".join(hex_bytes(0xff9a, 2)), entry=byte(0xff9c), cell=cell, facing=byte(0xcd03),
                 bank=byte(0xd08f), story=byte(0xffba), mode=byte(0xd0fa), dialogue=byte(0xffbc),
                 script=byte(0xffd6), banner=byte(0xffc1), DAA=hex_bytes(0xdaa0, 4),
                 D284=hex_bytes(0xd284, 4), D2AC=hex_bytes(0xd2ac, 2),
                 party=[f"{byte(address):02x}" for address in slots], hp=[word(address + 2) for address in slots])
    state["settled"] = (state["bank"] in (2, 3, 4, 5) and all(value.is_integer() for value in cell)
                        and not any(state[key] for key in ("mode", "dialogue", "script", "banner")))
    for key, value in state.items():
        assert row[key] == value, (name, key, row[key], value)
    return row


def perf_routes(old, actions, ends, observations, records, pinned):
    inherited = [{**route, "controls": ["m13"]} for route in old["perf"]]
    assert len(inherited) == 41
    prior = read(M13_PERF)
    assert prior["samples"] == 492 and not prior["nativeMismatches"]
    assert {(row["mode"], row["route"]) for row in prior["comparisons"]} == {
        (mode, route["id"]) for mode in ("legacy", "cold") for route in inherited
    }
    by_name = {row["name"]: row for row in records}
    perf = inherited[:]
    for map_id, name in APPROACHES.items():
        record = by_name[name] if name in by_name else supplemental_checkpoint(name, ends, observations)
        index, frame = record["index"], record["frame"]
        suffix = ends[index] - frame
        replay = actions[index:]
        if suffix:
            # Mid-action transition saves must already be in the released-key phase.
            assert frame >= ends[index - 1] + actions[index - 1][1]
            replay = [[None, suffix, 0], *replay]
        remaining = FRAMES_PER_SAMPLE
        window = []
        for key, hold, wait in replay:
            hold = min(hold, remaining)
            wait = min(wait, remaining - hold)
            window.append([key, hold, wait])
            remaining -= hold + wait
            if remaining == 0:
                break
        if remaining:
            window.append([None, remaining, 0])
        first_target = next(i for i, row in enumerate(observations[frame:frame + FRAMES_PER_SAMPLE], 1)
                            if row["map"] == map_id)
        perf.append(dict(id=f"region9-{map_id}", target=map_id,
                         source=relative(EVIDENCE / (name + ".bin")), sourceFrame=frame,
                         nextAction=index, releasedFramesBeforeNextAction=suffix, coldFirstTarget=first_target,
                         actions=window, controls=["m13"], allowRow4=True))
    assert len({route["id"] for route in perf}) == len(perf) == 47
    assert all(hold > 0 and wait >= 0 for route in perf for _, hold, wait in route["actions"])
    pinned.update(ROOT / route["source"] for route in perf)
    return perf


def main():
    provenance_path = INTEGRATION / "provenance.json"
    provenance = read(provenance_path)
    official = dict(name="official-region9", source=relative(START), sourceSHA256=START_SHA,
                    actions=relative(ACTIONS), result=relative(EVIDENCE / "result.json"),
                    frames=relative(EVIDENCE / "frames.jsonl"), indexBase=1,
                    contacts={map_id: n - 1 for map_id, n in CONTACTS.items()}, endpoint=ENDPOINT)
    old = read(M13_PLAN)
    region6 = old["region6Regression"]
    region7 = old["region7Regression"]
    region8 = {key: value for key, value in old["official"].items() if key != "contacts"}
    region5 = old["region5Regression"]
    region4 = old["region4Regression"]
    pinned = {M13_PLAN, M13_FREEZE, M13_PERF, M13_HANDOVER, START, WORK / "official-chain/official-region9-replay/end.bin"}

    actions, ends, observations, evidence = validate_replay(official, 810, 30368, 42, pinned)
    assert (evidence["totalActions"], evidence["totalFrames"]) == (810, 30368)
    assert sha(START) == sha(M13_HANDOVER) == evidence["sourceSHA256"] == START_SHA
    assert ENDPOINT == {key: evidence["end"][key] for key in ENDPOINT}
    assert sha(ACTIONS) == "0fddf1bda617aa11ee04608d9498de04fa7f5ab4fd03fdff3addaf4c9182ce4a"
    assert sha(WORK / "official-chain/official-region9-replay/end.bin") == "39440ffa00aab883c779c546b839b4a33256225e8fc76645ea33d6945a6870a7"
    native_dir = WORK / "official-chain/official-region9-replay"
    native_result = read(native_dir / "result.json")
    assert native_result["status"] == "COMPLETE"
    assert native_result["actionsSHA256"] == sha(ACTIONS)
    assert native_result["sourceSHA256"] == START_SHA
    assert sha(native_dir / "start.bin") == read(native_dir / "start.json")["sha256"]
    assert sha(native_dir / "end.bin") == native_result["end"]["sha256"]
    assert {key: native_result["end"][key] for key in ENDPOINT} == ENDPOINT
    pinned.update([native_dir / "result.json", native_dir / "start.json", native_dir / "start.bin"])
    for metadata in sorted((WORK / "checkpoints").glob("*.json")):
        checkpoint = metadata.with_suffix(".bin")
        assert sha(checkpoint) == read(metadata)["sha256"], checkpoint
        pinned.update([metadata, checkpoint])
    assert observations[ends[0]]["story"] == 25 and observations[ends[52]-1]["story"] == 26
    for map_id, n in CONTACTS.items():
        row = observations[ends[n] - 1] if n else evidence["initial"]
        assert row["map"] == map_id and (row["settled"] or (map_id == "01-16" and row["script"])), (map_id, n)

    r8_actions, _, _, r8_evidence = validate_replay(region8, 625, 21354, 32, pinned)
    assert region8["endpoint"] == {k:r8_evidence["end"][k] for k in region8["endpoint"]}
    assert (r8_evidence["end"]["map"],r8_evidence["end"]["story"]) == ("01-15",25)
    r7_actions, _, _, r7_evidence = validate_replay(region7, 1328, 70186, 43, pinned)
    r6_actions, _, _, r6_evidence = validate_replay(region6, 717, 63131, 42, pinned)
    r5_actions, _, _, r5_evidence = validate_replay(region5, 1669, 55206, 52, pinned)
    r4_actions, _, _, r4_evidence = validate_replay(region4, 262, 14572, 262, pinned)
    assert r4_evidence["end"]["stateSHA256"] == r5_evidence["sourceSHA256"]
    assert endpoint_flags(ROOT / region5["result"].replace("result.json", "end.bin"),
                          r5_evidence["end"]) == region5["endpoint"]
    for key in ("map", "story", "ticks", "mode", "bank", "dialogue", "player", "camera", "scroll"):
        assert evidence["initial"][key] == r8_evidence["end"][key], key

    qa_path = ROOT / old["oldQA"]
    history = read(qa_path)
    pinned.add(qa_path)
    pinned.update(ROOT / route["source"] for route in history)
    qa_totals = dict(routes=len(history) + 6,
                     actions=len(actions) + len(r8_actions) + len(r7_actions) + len(r6_actions) + len(r5_actions) + len(r4_actions) +
                     sum(len(route["actions"]) for route in history),
                     frames=frame_count(actions) + frame_count(r8_actions) + frame_count(r7_actions) + frame_count(r6_actions) + frame_count(r5_actions) + frame_count(r4_actions) +
                     sum(frame_count(route["actions"]) for route in history))
    assert qa_totals == dict(routes=39, actions=6507, frames=338952)
    assert len({official["name"], region8["name"], region7["name"], region6["name"], region5["name"], region4["name"],
                *(route["name"] for route in history)}) == qa_totals["routes"]
    perf = perf_routes(old, actions, ends, observations, evidence["records"], pinned)
    clips = preview_clips(ends, observations)

    runtime = {}
    m13_hashes = read(M13_FREEZE)
    assert len(m13_hashes) == 1116
    for name, digest in m13_hashes.items():
        assert sha(ROOT / name) == digest, name
    for base, key in ((M13, "m13RuntimeSHA256"), (WORK, "m14RuntimeSHA256")):
        root = base / "runtime"
        expected = provenance[key]
        assert set(expected) == {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
        for name, digest in expected.items():
            file = root / name
            assert sha(file) == digest, file
            if base == M13:
                assert m13_hashes[relative(file)] == digest, file
            runtime[relative(file)] = digest
    for file in pinned:
        if relative(file) in m13_hashes:
            assert sha(file) == m13_hashes[relative(file)], file
    new_maps = [row["id"] for row in provenance["newMaps"]]
    assert set(new_maps) == set(APPROACHES)
    assert set(CONTACTS) == set(new_maps) | {row["id"] for row in provenance["reusedMaps"]}
    unplated_maps = sorted({row["map"] for row in observations} - CONTACTS.keys())
    pinned.update(ROOT / row[key] for row in provenance["newMaps"]
                  for key in ("source", "originalCLIMetadata"))
    pinned.update(ROOT / row["source"] for row in provenance["reusedMaps"])
    scope_path = WORK / "region9-scope.json"
    pinned.update(ROOT / row["nativePNG"] for row in read(scope_path)["maps"])
    pinned.update([scope_path, provenance_path, WORK / "art/batch-manifest.json",
                   WORK / "outer-runs/m14-region9-watch-resume.sh"])
    pinned.update(WORK / "scripts" / name for name in (
        "prepare-outer.py", "prepare-art.py", "integrate.py", "outer-common.cjs",
        "coverage-attribution.cjs", "region9-qa.cjs", "region9-perf.cjs",
        "region9-perf-summary.py", "region9-preview.cjs", "region9-contact.py", "run-region9-outer.sh"))
    publish("outer-plan.json", dict(official=official, region8Regression=region8, region7Regression=region7, region6Regression=region6, region5Regression=region5,
                                   region4Regression=region4, newMaps=new_maps,
                                   unplatedOfficialMaps=unplated_maps, oldQA=relative(qa_path),
                                   qaTotals=qa_totals, perf=perf, savedM13=relative(M13_PERF), clips=clips))
    pinned.add(INTEGRATION / "outer-plan.json")
    publish("outer-freeze.json", {**m13_hashes, **runtime, **{relative(p): sha(p) for p in sorted(pinned)}})
    print("Verified 810 official actions, 30368 frames, 42 records and the story-26 endpoint.")
    print(f"Frozen {len(runtime)} runtime files and {len(pinned)} inputs for 39 QA routes and 47 perf routes.")


if __name__ == "__main__":
    main()
