import os, subprocess, sys, unittest
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

class ReplProtocol(unittest.TestCase):
    def test_missing_repl_is_typed(self):
        code = "import sys;sys.path.insert(0,%r)\nimport soil_kernel as k\nprint(k.REPL)\n" % HERE
        env = dict(os.environ, SOIL_REPL="/nonexistent/soil-repl")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
        self.assertIn("/nonexistent/soil-repl", out.stdout + out.stderr)

if __name__ == "__main__":
    unittest.main(verbosity=2)
