import unittest

from routing import Routes, blocked


class Routing(unittest.TestCase):
    def setUp(self):
        self.a, self.b = Routes(":memory:"), Routes(":memory:")
        self.a.db.execute("insert into refs values(1,10,101,'Иван')")
        self.b.db.execute("insert into refs values(2,20,102,'Иван')")

    def test_inbox(self):
        self.assertEqual(self.a.target(10, 10, 1), 101)
        self.assertEqual(self.b.target(20, 20, 2), 102)
        self.assertIsNone(self.a.target(10, 10, None))
        self.assertIsNone(self.a.target(10, 10, 2))
        self.assertIsNone(self.b.target(20, 10, 1))

    def test_split(self):
        self.a.db.execute("insert into topics values(101,30)")
        self.assertEqual(self.a.thread(101), 30)
        self.assertEqual(self.a.target(10, 30, None), 101)
        self.assertIsNone(self.b.target(20, 30, None))

    def test_codes(self):
        for s in [
            "код подтверждения 3415",
            "Код: AB12",
            "Ваш код 111 222",
            "123456",
            "OTP 11-22",
            "verificationcodes_bot",
            "Коды подтверждения",
            "Код для входа",
            "Пароль: ABC",
            "Вход в MAX 2233",
            "1 2 3 4",
            "your code is 445512",
        ]:
            self.assertTrue(blocked(s), s)
        for s in ["Привет", "Встреча в 15:30", "Заказ 123456", "Отправь документ"]:
            self.assertFalse(blocked(s), s)

    def test_once(self):
        self.assertTrue(self.a.claim("t:1"))
        self.assertFalse(self.a.claim("t:1"))


if __name__ == "__main__":
    unittest.main()
