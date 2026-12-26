import importlib.machinery
import importlib.util
import os
import pwd
import types
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_program():
    path = os.path.join(HERE, "citron-mail")
    loader = importlib.machinery.SourceFileLoader("citron_mail", path)
    spec = importlib.util.spec_from_loader("citron_mail", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


cm = load_program()


def shipped(name):
    with open(os.path.join(HERE, name), encoding="ascii") as f:
        return f.read()


class Config(unittest.TestCase):

    def test_shipped_example(self):
        conf = cm.parse_config(shipped("conf/mail.conf"))
        self.assertEqual(conf["address"], "citron@melon.org")
        self.assertEqual(conf["login"], "citron@melon.org")
        self.assertEqual(conf["name"], "")
        self.assertEqual(conf["imap_port"], 1143)
        self.assertEqual(conf["max_sent_per_day"], 20)

    def test_values(self):
        conf = cm.parse_config("citron-mail-config 1\n"
                               "address a@b.example\n"
                               "name Citron O'Brien-Smith\n"
                               "login x@b.example\n"
                               "smtp_port 2525\n")
        self.assertEqual(conf["name"], "Citron O'Brien-Smith")
        self.assertEqual(conf["login"], "x@b.example")
        self.assertEqual(conf["smtp_port"], 2525)

    def test_errors(self):
        for text in ("",
                     "citron-mail-config 2\naddress a@b.example\n",
                     "address a@b.example\n",
                     "citron-mail-config 1\n",
                     "citron-mail-config 1\naddress a@b.example\nfoo 1\n",
                     "citron-mail-config 1\naddress a@b.example\n"
                     "address c@b.example\n",
                     "citron-mail-config 1\naddress a@b.example \n",
                     "citron-mail-config 1\naddress  a@b.example\n",
                     "citron-mail-config 1\naddress a@localhost\n",
                     "citron-mail-config 1\naddress a@b.example\n"
                     "imap_port 70000\n",
                     "citron-mail-config 1\naddress a@b.example\n"
                     "imap_port 0143\n",
                     "citron-mail-config 1\naddress a@b.example\n"
                     "name two  spaces\n",
                     "citron-mail-config 1\naddress a@b.example\n"
                     "login\n"):
            with self.subTest(text=text), self.assertRaises(cm.ConfigError):
                cm.parse_config(text)

    def test_recipients(self):
        self.assertEqual(cm.parse_recipients(shipped("conf/recipients")),
                         set())
        self.assertEqual(cm.parse_recipients("# x\n\n  A@B.example \n"),
                         {"a@b.example"})
        with self.assertRaises(cm.ConfigError):
            cm.parse_recipients("a@b.example, c@d.example\n")

    def test_password(self):
        self.assertEqual(cm.parse_password("abc-DEF_123=\n"), "abc-DEF_123=")
        for bad in ("short", 'quo"te12', "back\\slash", "has space1",
                    "two\nlines1", "hash#hash", "x" * 257):
            with self.subTest(bad=bad), self.assertRaises(cm.ConfigError):
                cm.parse_password(bad)


class Secret(unittest.TestCase):

    def st(self, uid, gid, mode):
        return types.SimpleNamespace(st_uid=uid, st_gid=gid,
                                     st_mode=0o100000 | mode)

    def test_modes(self):
        me = pwd.getpwuid(os.getuid())
        cm.grp.getgrgid(me.pw_gid)  # the group must exist for the test
        bad = [(1, me.pw_gid, 0o640), (0, me.pw_gid + 1, 0o640),
               (0, me.pw_gid, 0o644), (0, me.pw_gid, 0o660),
               (0, me.pw_gid, 0o2640)]
        for uid, gid, mode in bad:
            with self.subTest(mode=oct(mode)), \
                    self.assertRaises(cm.ConfigError):
                cm.check_secret("p", self.st(uid, gid, mode), me)


CONF = {"address": "citron@melon.org", "name": "", "max_message_bytes":
        10000, "max_recipients": 2, "recipients": {"a@x.example",
                                                   "b@x.example"}}


def message(headers, body="hi\n"):
    return ("".join(f"{h}\n" for h in headers) + "\n" + body).encode()


class Send(unittest.TestCase):

    def test_ok(self):
        why, rcpts = cm.check_message(message([
            "From: Citron <citron@melon.org>", "To: A@x.example",
            "Cc: b@x.example", "Subject: s"]), CONF)
        self.assertIsNone(why)
        self.assertEqual(rcpts, ["a@x.example", "b@x.example"])

    def test_rejects(self):
        cases = [
            ["From: other@melon.org", "To: a@x.example"],
            ["From: citron@melon.org", "From: citron@melon.org",
             "To: a@x.example"],
            ["From: citron@melon.org, other@melon.org", "To: a@x.example"],
            ["From: citron@melon.org"],
            ["From: citron@melon.org", "To: c@x.example"],
            ["From: citron@melon.org", "To: a@x.example",
             "Bcc: c@x.example"],
            ["From: citron@melon.org", "To: a@x.example",
             "Reply-To: c@x.example"],
            ["From: citron@melon.org",
             "To: a@x.example, b@x.example, a@x.example"],
        ]
        for headers in cases:
            with self.subTest(headers=headers):
                why, _ = cm.check_message(message(headers), CONF)
                self.assertIsNotNone(why)
        big = message(["From: citron@melon.org", "To: a@x.example"],
                      "x" * 10000)
        self.assertEqual(cm.check_message(big, CONF)[0], "too large")

    def test_name(self):
        conf = dict(CONF, name="Citron")
        ok = ["To: a@x.example"]
        self.assertIsNone(cm.check_message(
            message(["From: Citron <citron@melon.org>"] + ok), conf)[0])
        self.assertIsNotNone(cm.check_message(
            message(["From: Evil <citron@melon.org>"] + ok), conf)[0])


class Generated(unittest.TestCase):

    def test_rc_files(self):
        conf = cm.parse_config(shipped("conf/mail.conf"))
        conf["password"] = "secret-PW_1"
        f = cm.fetchmailrc(conf)
        self.assertIn('user "citron@melon.org" password "secret-PW_1"', f)
        self.assertIn("service 1143", f)
        self.assertIn('mda "/usr/lib/citron/citron-mail deliver"', f)
        m = cm.msmtprc(conf)
        self.assertIn("password secret-PW_1\n", m)
        self.assertIn("port 1025\n", m)
        self.assertIn("from citron@melon.org\n", m)


class Style(unittest.TestCase):

    def test_printable_ascii(self):
        for d, _, names in os.walk(HERE):
            if "/." in d or "__pycache__" in d:
                continue
            for name in names:
                with open(os.path.join(d, name), "rb") as f:
                    data = f.read()
                bad = [b for b in data if b != 10 and not 32 <= b < 127]
                self.assertEqual(bad, [], os.path.join(d, name))


if __name__ == "__main__":
    unittest.main()
