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

  def test_silent_cases(self):
    for CS, CC in (
      (car_state(left_blinker=True, right_bs=True), structs.CarControl()),  # other side
      (car_state(left_blinker=True, right_blinker=True, left_bs=True, right_bs=True), structs.CarControl()),  # hazards
      (car_state(left_bs=True), structs.CarControl()),  # no blinker
      (car_state(left_blinker=True, left_bs=True), structs.CarControl(enabled=True)),  # engaged
      (car_state(left_blinker=True, left_bs=True), structs.CarControl(latActive=True)),  # MADS steering
    ):
      self.assertFalse(any(run(make_chime(), CS, CC, 300)), (CS, CC))
    self.assertFalse(any(run(make_chime(False), car_state(left_blinker=True, left_bs=True), structs.CarControl(), 300)))

  def test_flag_from_param(self):
    car_name = "TOYOTA_RAV4_TSS2"
    for chime_param, bsm, expected in ((True, True, True), (False, True, False), (True, False, False)):
      fingerprint = gen_empty_fingerprint()
      if bsm:
        fingerprint[0][0x3F6] = 8
      CarInterface = interfaces[car_name]
      CP = CarInterface.get_params(car_name, fingerprint, [], False, False, False)
      CP_SP = CarInterface.get_params_sp(CP, car_name, fingerprint, [], False, False, False)
      setup_interfaces(CarInterface, CP, CP_SP, [{"BlindSpotChime": chime_param}])
      self.assertEqual(bool(CP_SP.flags & ToyotaFlagsSP.BSM_CAR_CHIME), expected)

  def test_flag_lexus_rx_smartdsu(self):
    # 2016-19 RX with a smartDSU: BSM comes from Enhanced BSM, so the beep follows it.
    car_name = "LEXUS_RX"
    for enhanced_bsm, chime_param, expected in (("1", "1", True), ("0", "1", False), ("1", "0", False)):
      fingerprint = gen_empty_fingerprint()
      fingerprint[0][0x2FF] = 8
      CarInterface = interfaces[car_name]
      CP = CarInterface.get_params(car_name, fingerprint, [], True, False, False)
      CP_SP = CarInterface.get_params_sp(CP, car_name, fingerprint, [], True, False, False)
      setup_interfaces(CarInterface, CP, CP_SP, [{"ToyotaEnhancedBsm": enhanced_bsm}, {"BlindSpotChime": chime_param}])
      self.assertEqual(bool(CP_SP.flags & ToyotaFlagsSP.BSM_CAR_CHIME), expected, (enhanced_bsm, chime_param))

  def lkas_hud_beeps(self, chime_param, CS, CC, frames):
    car_name = "TOYOTA_RAV4_TSS2"
    fingerprint = gen_empty_fingerprint()
    fingerprint[0][0x3F6] = 8
    CarInterface = interfaces[car_name]
    CP = CarInterface.get_params(car_name, fingerprint, [], False, False, False)
    CP_SP = CarInterface.get_params_sp(CP, car_name, fingerprint, [], False, False, False)
    setup_interfaces(CarInterface, CP, CP_SP, [{"BlindSpotChime": chime_param}])
    CI = CarInterface(CP, CP_SP)
    CI.CS.out = CS
    CI.CS.lkas_hud = {}
    parser = CANParser(DBC[car_name][Bus.pt], [("LKAS_HUD", 0)], 0)
    beeps = []
    for frame in range(frames):
      _, sends = CI.apply(CC.as_reader(), structs.CarControlSP(), frame * 10_000_000)
      for addr, dat, bus in sends:
        if addr == LKAS_HUD:
          self.assertEqual(bus, 0)
          parser.update([(frame * 10_000_000, [(addr, dat, bus)])])
          beeps.append((frame, parser.vl["LKAS_HUD"]["TWO_BEEPS"]))
    return beeps

  def test_pcm_cancel_still_beeps(self):
    # The existing PCM cancel TWO_BEEPS path is unchanged with the chime on or off.
    for chime_param in (True, False):
      CC = structs.CarControl()
      CC.cruiseControl.cancel = True
      beeps = self.lkas_hud_beeps(chime_param, car_state(), CC, 30)
      self.assertEqual([f for f, v in beeps if v], list(range(30)))

  def test_carcontroller_silent_when_engaged_or_off(self):
    CS = car_state(left_blinker=True, left_bs=True)
    self.assertFalse(any(v for _, v in self.lkas_hud_beeps(False, CS, structs.CarControl(), 300)))
    self.assertFalse(any(v for _, v in self.lkas_hud_beeps(True, CS, structs.CarControl(enabled=True), 300)))

  def test_carcontroller_sends_two_beeps(self):
    beeps = self.lkas_hud_beeps(True, car_state(left_blinker=True, left_bs=True), structs.CarControl(), COOLDOWN_FRAMES + 50)
    beep_frames = [f for f, v in beeps if v]
    # Two beeps in 5.5 s: one after the confirm delay, the next a full cooldown later.
    first = CONFIRM_FRAMES - 1
    expected = list(range(first, first + BEEP_FRAMES)) + list(range(first + COOLDOWN_FRAMES, first + COOLDOWN_FRAMES + BEEP_FRAMES))
    self.assertEqual(beep_frames, expected)
    # Periodic LKAS_HUD keeps going with TWO_BEEPS cleared afterwards.
    self.assertTrue(any(f > beep_frames[-1] and not v for f, v in beeps))


if __name__ == "__main__":
  unittest.main()
