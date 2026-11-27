"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import unittest

from opendbc.car import Bus, gen_empty_fingerprint, structs
from opendbc.car.car_helpers import interfaces
from opendbc.car.toyota.values import DBC
from opendbc.can import CANParser
from opendbc.sunnypilot.car.interfaces import setup_interfaces
from opendbc.sunnypilot.car.toyota.bsm_car_chime import BEEP_FRAMES, CONFIRM_FRAMES, COOLDOWN_FRAMES, BsmCarChime
from opendbc.sunnypilot.car.toyota.values import ToyotaFlagsSP

LKAS_HUD = 0x412
CAR_CHIME_ON = [{"BlindSpotChime": True}, {"BlindSpotCarChime": True}]


def chime_params(chime=True, car_chime=True, quiet=False):
  return [{"BlindSpotChime": chime}, {"BlindSpotCarChime": car_chime}, {"QuietMode": quiet}]


def make_chime(enabled=True):
  CP_SP = structs.CarParamsSP()
  if enabled:
    CP_SP.flags |= ToyotaFlagsSP.BSM_CAR_CHIME.value
  return BsmCarChime(CP_SP)


def car_state(left_blinker=False, right_blinker=False, left_bs=False, right_bs=False):
  return structs.CarState(leftBlinker=left_blinker, rightBlinker=right_blinker, leftBlindspot=left_bs, rightBlindspot=right_bs)


def run(chime, CS, CC, frames):
  return [chime.update(CS, CC) for _ in range(frames)]


class TestBsmCarChime(unittest.TestCase):
  def test_one_beep_per_event_and_cooldown(self):
    chime = make_chime()
    CS, CC = car_state(left_blinker=True, left_bs=True), structs.CarControl()
    out = run(chime, CS, CC, COOLDOWN_FRAMES * 2 + 50)
    # Confirm delay, then a short pulse, then nothing until the cooldown ends.
    first = out.index(True)
    self.assertEqual(first, CONFIRM_FRAMES - 1)
    self.assertEqual(out[first:first + BEEP_FRAMES], [True] * BEEP_FRAMES)
    self.assertFalse(any(out[first + BEEP_FRAMES:first + COOLDOWN_FRAMES]))
    self.assertTrue(out[first + COOLDOWN_FRAMES])
    self.assertEqual(sum(out), 3 * BEEP_FRAMES)  # at most one beep per 5 s

  def test_cooldown_survives_condition_dropping(self):
    chime = make_chime()
    on, off, CC = car_state(right_blinker=True, right_bs=True), car_state(), structs.CarControl()
    self.assertTrue(any(run(chime, on, CC, CONFIRM_FRAMES)))
    run(chime, off, CC, 50)
    self.assertFalse(any(run(chime, on, CC, COOLDOWN_FRAMES - 50 - CONFIRM_FRAMES - 1)))

  def test_beeps_engaged_too(self):
    # Engaged, MADS steering only, and disengaged all give the same single beep.
    CS = car_state(left_blinker=True, left_bs=True)
    for CC in (structs.CarControl(enabled=True, latActive=True), structs.CarControl(latActive=True), structs.CarControl()):
      out = run(make_chime(), CS, CC, COOLDOWN_FRAMES)
      self.assertEqual(sum(out), BEEP_FRAMES, CC)
      self.assertEqual(out.index(True), CONFIRM_FRAMES - 1)

  def test_silent_cases(self):
    for CS, CC in (
      (car_state(left_blinker=True, right_bs=True), structs.CarControl()),  # other side
      (car_state(left_blinker=True, right_blinker=True, left_bs=True, right_bs=True), structs.CarControl()),  # hazards
      (car_state(left_bs=True), structs.CarControl()),  # no blinker
    ):
      self.assertFalse(any(run(make_chime(), CS, CC, 300)), (CS, CC))
    self.assertFalse(any(run(make_chime(False), car_state(left_blinker=True, left_bs=True), structs.CarControl(), 300)))

  def test_flag_from_param(self):
    car_name = "TOYOTA_RAV4_TSS2"
    for params, bsm, expected in (
      (chime_params(), True, True),
      (chime_params(chime=False), True, False),
      (chime_params(car_chime=False), True, False),  # opt-in: device chime alone is not enough
      (chime_params(quiet=True), True, False),  # Quiet Mode mutes the car beep too
      (chime_params(), False, False),  # no BSM
      ([{"BlindSpotChime": True}], True, False),  # BlindSpotCarChime missing: default off
      ([], True, False),
    ):
      fingerprint = gen_empty_fingerprint()
      if bsm:
        fingerprint[0][0x3F6] = 8
      CarInterface = interfaces[car_name]
      CP = CarInterface.get_params(car_name, fingerprint, [], False, False, False)
      CP_SP = CarInterface.get_params_sp(CP, car_name, fingerprint, [], False, False)
      setup_interfaces(CarInterface, CP, CP_SP, params)
      self.assertEqual(bool(CP_SP.flags & ToyotaFlagsSP.BSM_CAR_CHIME), expected, (params, bsm))

  def test_flag_lexus_rx_tss2(self):
    # 2020-22 RX (TSS2): stock BSM on 0x3F6, no smartDSU or Enhanced BSM needed.
    car_name = "LEXUS_RX_TSS2"
    for bsm, chime_param, expected in ((True, "1", True), (False, "1", False), (True, "0", False)):  # params as strings
      fingerprint = gen_empty_fingerprint()
      if bsm:
        fingerprint[0][0x3F6] = 8
      CarInterface = interfaces[car_name]
      CP = CarInterface.get_params(car_name, fingerprint, [], False, False, False)
      CP_SP = CarInterface.get_params_sp(CP, car_name, fingerprint, [], False, False)
      setup_interfaces(CarInterface, CP, CP_SP, [{"BlindSpotChime": chime_param}, {"BlindSpotCarChime": chime_param},
                                                 {"QuietMode": "0"}, {"HyundaiLongitudinalTuning": "0"}])
      self.assertEqual(bool(CP_SP.flags & ToyotaFlagsSP.BSM_CAR_CHIME), expected, (bsm, chime_param))

  def lkas_hud_beeps(self, params, CS, CC, frames, count_addr=None):
    car_name = "TOYOTA_RAV4_TSS2"
    fingerprint = gen_empty_fingerprint()
    fingerprint[0][0x3F6] = 8
    CarInterface = interfaces[car_name]
    CP = CarInterface.get_params(car_name, fingerprint, [], False, False, False)
    CP_SP = CarInterface.get_params_sp(CP, car_name, fingerprint, [], False, False)
    setup_interfaces(CarInterface, CP, CP_SP, params)
    CI = CarInterface(CP, CP_SP)
    CI.CS.out = CS
    CI.CS.lkas_hud = {}
    CI.CS.pcm_acc_status = 0  # set by CarState.update on this base
    parser = CANParser(DBC[car_name][Bus.pt], [("LKAS_HUD", 0)], 0)
    beeps = []
    self.other_frames = 0
    for frame in range(frames):
      _, sends = CI.apply(CC.as_reader(), structs.CarControlSP(), frame * 10_000_000)
      self.other_frames += any(addr == count_addr for addr, _, _ in sends)
      for addr, dat, bus in sends:
        if addr == LKAS_HUD:
          self.assertEqual(bus, 0)
          parser.update([(frame * 10_000_000, [(addr, dat, bus)])])
          beeps.append((frame, parser.vl["LKAS_HUD"]["TWO_BEEPS"]))
    return beeps

  def test_pcm_cancel_still_beeps(self):
    # The existing PCM cancel TWO_BEEPS path is unchanged with the chime on or off.
    for params in (CAR_CHIME_ON, []):
      CC = structs.CarControl()
      CC.cruiseControl.cancel = True
      beeps = self.lkas_hud_beeps(params, car_state(), CC, 30)
      self.assertEqual([f for f, v in beeps if v], list(range(30)))

  def test_carcontroller_silent_when_engaged_or_off(self):
    CS = car_state(left_blinker=True, left_bs=True)
    for params, CC in (
      ([], structs.CarControl()),
      ([{"BlindSpotChime": True}], structs.CarControl()),  # default off
      (chime_params(quiet=True), structs.CarControl()),  # Quiet Mode
    ):
      self.assertFalse(any(v for _, v in self.lkas_hud_beeps(params, CS, CC, 300)), params)

  def test_carcontroller_beeps_engaged(self):
    # Engaged and steering: one beep on LKAS_HUD, steering command still sent every frame.
    CC = structs.CarControl(enabled=True, latActive=True)
    beeps = self.lkas_hud_beeps(CAR_CHIME_ON, car_state(left_blinker=True, left_bs=True), CC, COOLDOWN_FRAMES,
                                count_addr=0x2E4)
    first = CONFIRM_FRAMES - 1
    self.assertEqual([f for f, v in beeps if v], list(range(first, first + BEEP_FRAMES)))
    self.assertEqual(dict(beeps)[first + BEEP_FRAMES], 0)  # falling edge clears right away
    self.assertEqual(self.other_frames, COOLDOWN_FRAMES)  # STEERING_LKA every frame

  def test_carcontroller_sends_two_beeps(self):
    beeps = self.lkas_hud_beeps(CAR_CHIME_ON, car_state(left_blinker=True, left_bs=True), structs.CarControl(), COOLDOWN_FRAMES + 50)
    beep_frames = [f for f, v in beeps if v]
    # Two beeps in 5.5 s: one after the confirm delay, the next a full cooldown later.
    first = CONFIRM_FRAMES - 1
    expected = list(range(first, first + BEEP_FRAMES)) + list(range(first + COOLDOWN_FRAMES, first + COOLDOWN_FRAMES + BEEP_FRAMES))
    self.assertEqual(beep_frames, expected)
    # Falling edge: LKAS_HUD goes out on the very next frame with TWO_BEEPS cleared, not at the next 1/5 s send.
    sent = dict(beeps)
    for end in (first + BEEP_FRAMES, first + COOLDOWN_FRAMES + BEEP_FRAMES):
      self.assertIn(end, sent)
      self.assertEqual(sent[end], 0)
    # Periodic LKAS_HUD keeps going with TWO_BEEPS cleared afterwards.
    self.assertTrue(any(f > beep_frames[-1] and not v for f, v in beeps))

  def test_ended_is_one_frame_after_the_pulse(self):
    chime = make_chime()
    CS, CC = car_state(left_blinker=True, left_bs=True), structs.CarControl()
    ended = []
    for _ in range(COOLDOWN_FRAMES):
      chime.update(CS, CC)
      ended.append(chime.ended)
    self.assertEqual([i for i, e in enumerate(ended) if e], [CONFIRM_FRAMES - 1 + BEEP_FRAMES])


if __name__ == "__main__":
  unittest.main()
