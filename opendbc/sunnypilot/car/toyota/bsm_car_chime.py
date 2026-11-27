"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

from opendbc.car import DT_CTRL, structs
from opendbc.sunnypilot.car.toyota.values import ToyotaFlagsSP

# Same timing as openpilot's BlindspotChime: the blinker and the same-side detection
# must agree for CONFIRM_S, then at most one beep per COOLDOWN_S.
CONFIRM_FRAMES = round(0.2 / DT_CTRL)
COOLDOWN_FRAMES = round(5.0 / DT_CTRL)
# How long LKAS_HUD carries TWO_BEEPS for one beep, sent every frame like the PCM cancel path.
BEEP_FRAMES = round(0.1 / DT_CTRL)


class BsmCarChime:
  """Plays the car's own double beep (LKAS_HUD TWO_BEEPS) for the blind-spot chime.

  Engaged or not, like the device chime. TWO_BEEPS is its own LKAS_HUD bit, so it is OR'd
  with the PCM cancel beep and leaves LDA_ALERT and the steering messages alone.
  One beep per event, rate limited by COOLDOWN_FRAMES.
  """

  def __init__(self, CP_SP: structs.CarParamsSP):
    self.enabled = bool(CP_SP.flags & ToyotaFlagsSP.BSM_CAR_CHIME)
    self.frame = 0
    self._condition_frames = 0
    self._next_allowed = 0
    self._beep_until = 0
    self._last_beep = False
    # True for the one frame the beep goes from on to off, so LKAS_HUD is sent right away with
    # TWO_BEEPS cleared instead of staying latched until the next periodic send.
    self.ended = False

  def update(self, CS: structs.CarState, CC: structs.CarControl) -> bool:
    """Call once per control frame. Returns True while TWO_BEEPS should be set."""
    beep = self._update(CS, CC)
    self.ended = self._last_beep and not beep
    self._last_beep = beep
    return beep

  def _update(self, CS: structs.CarState, CC: structs.CarControl) -> bool:
    frame = self.frame
    self.frame += 1
    if not self.enabled:
      return False

    hazard = CS.leftBlinker and CS.rightBlinker
    occupied = (not hazard) and ((CS.leftBlinker and CS.leftBlindspot) or (CS.rightBlinker and CS.rightBlindspot))

    if not occupied:
      self._condition_frames = 0
    else:
      self._condition_frames += 1
      if self._condition_frames >= CONFIRM_FRAMES and frame >= self._next_allowed:
        self._next_allowed = frame + COOLDOWN_FRAMES
        self._beep_until = frame + BEEP_FRAMES

    return frame < self._beep_until
