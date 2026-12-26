import uuid
import pytest
from fastapi import HTTPException
import app
import users as U

def make():
    name = "t" + uuid.uuid4().hex[:12]
    return name, "Bearer " + U.signup(U.Login(name=name, password="password123"))["token"]

def test_signup_login_and_pay():
    a, ta = make()
    b, tb = make()
    U.pay(U.Pay(to=b, amount=2500), "k1", ta)
    U.pay(U.Pay(to=b, amount=2500), "k1", ta)
    assert (U.me(ta)["balance"], U.me(tb)["balance"]) == (97500, 102500)
    assert U.login(U.Login(name=a, password="password123"))["token"]

def test_bad_password_and_token_rejected():
    a, ta = make()
    for call in (lambda: U.login(U.Login(name=a, password="wrongpass1")), lambda: U.me(ta + "0")):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 401
