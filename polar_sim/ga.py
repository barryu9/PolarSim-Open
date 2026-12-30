"""Gaussian approximation recursion, with numerical phi and stable inversion."""
from functools import lru_cache
import math
from scipy.integrate import quad
from scipy.optimize import brentq

def log_phi(m):
    if m<=0:return 0.
    if m<1e-5:return -m/2+m*m/8-m**3/8
    def sech(x):
        z=math.exp(-x);return 2*z/(1+z*z)
    if m<=1:
        integral=quad(lambda t:math.exp(-t*t/4)*sech(math.sqrt(m)*t/2),0,16,epsabs=1e-13,epsrel=1e-12)[0]
        return -m/4+math.log(integral/math.sqrt(math.pi))
    integral=quad(lambda z:sech(z/2)*math.exp(-z*z/(4*m)),0,80,epsabs=1e-13,epsrel=1e-12)[0]
    return -m/4-.5*math.log(4*math.pi*m)+math.log(2*integral)

def minus_mean(m):
    if m==0:return 0.
    lp=log_phi(m)
    target=lp+math.log(2-math.exp(lp)) if lp<-10 else math.log1p(-math.expm1(lp)**2)
    if target>-1e-12:return max(0,-2*target)
    return brentq(lambda v:log_phi(v)-target,0,m,xtol=1e-12,rtol=1e-12)

@lru_cache(maxsize=24)
def means(n,rate,ebn0):
    values=[4*rate*10**(ebn0/10)]
    while len(values)<n:values=[v for m in values for v in (minus_mean(m),2*m)]
    return tuple(values)
