"""Core factor test implementations.

Flask routes and FactorEvaluationSession should stay as thin orchestration layers;
test logic lives in this package.
"""

from tools.factors.tester_calc.CrossSectionIC import CrossSectionIC
from tools.factors.tester_calc.NextReturns import NextReturns
