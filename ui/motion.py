"""How long things move, in milliseconds: one table for the whole app.

What moves or changes its size uses OutCubic. Fades and anything that shows time passing are linear.
The tiles spring back (OutBack) after a press, and the glow around the border eases in and out.
Read these when an animation starts or is made (motion.OPEN), so that reduce() reaches them all.
"""

TOUCH = 100  # a press, and fades of what is inside something
CHANGE = 180  # leaving, switches, small changes
OPEN = 260  # opening, and anything that gets another size or value
SWEEP = 800  # dials and lines that fill when the window opens or the page changes
GLOW = 1300  # the coloured border and a script's pulse
SKY = 6000  # the weather on a large tile after the window opens; only if decorate

decorate = True  # whether things may move that carry no information


def reduce():
    """For people who turned animations off in their system: everything is there at once."""
    global TOUCH, CHANGE, OPEN, SWEEP, GLOW, decorate
    TOUCH = CHANGE = OPEN = SWEEP = GLOW = 1  # not 0: an animation of 0 ms finishes inside its own start()
    decorate = False
