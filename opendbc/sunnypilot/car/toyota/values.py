"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from enum import IntFlag


class ToyotaFlagsSP(IntFlag):
  # Same value as the main sunnypilot fork so the flag reads the same on both bases.
  BSM_CAR_CHIME = 128


class ToyotaSafetyFlagsSP:
  DEFAULT = 0
  UNSUPPORTED_DSU = 1
