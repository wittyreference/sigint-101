# How SIGINT 101 looks and feels

A calm instrument with one thing on it at a time. The look is an old green computer terminal; the manners are those of a good
measuring device: large, plain, and never pretending. What the course is for stands in [PRODUCT.md](PRODUCT.md).

## The screen
- Fixed at 800 × 480 pixels, worked with a finger. It has to do its job without a keyboard.
- One task a screen. The status bar on top always has the way out: **Back**, or **Exit** on the home screen.
- What the learner presses is large: main buttons are 72 to 80 pixels high.
- Text to read is at least 18 pixels, a small label at least 13.
- The button that goes on is always in sight. Where the learner works with an instrument, everything fits without scrolling.
  If it doesn't fit, the words get fewer; the type doesn't get smaller.

## A lesson
- A step is cut into short screens: words, a picture, the instrument, the question, the result, what to remember.
- One idea a screen, about 50 words. That is a guide, not a limit.
- The learner reads what is about to happen first, and then sees it.
- The waterfall gets a screen of its own. So do tuner and gain, with a strip of the live waterfall above them, so that a press
  shows what it does.
- What a question needs stands before it. The answer doesn't.
- Seven lessons have this form: 1 to 4, 12, 40 and 41. For the others it is the aim.

## The waterfall
- Across, one pixel for each measured value; down, a few pixels for each sweep. Nothing is filled in between, and nothing is
  drawn that wasn't measured.
- Colour shows power, from blue (weak) through green and yellow to red (strong). In red-night the scale is red alone.
  So a text should say "colour", not "brightness": red is the strongest and is darker than yellow. Some older texts don't yet.
- If the radio can't be used, the screen says so and gives the reason. A quiet band is simply shown quiet.
- Replayed signals carry the word REPLAY. They never count as a reception.

## Look
| Theme | For | Ground | Text | Warning |
|---|---|---|---|---|
| dark (standard) | indoors | `#040806` | `#2ee66a` | `#ffcf4d` |
| sunlight | outside, no glow | `#eef3e6` | `#0b3d1f` | `#4a3400` |
| red-night | keeping night vision, red only | `#000000` | `#ff7070` | `#f44e4e` |

- Type: PT Mono; Russo One for large titles. Both are stored on the device, so nothing is loaded from the network.
- Square corners and double lines. A faint glow and scan lines in the dark themes, and only as far as the text stays easy to read.
- Colours come from the names at the top of `sigint101/static/app.css`, never as a value of their own in a page.
- Nothing is told by colour alone. A sign or a word says it too.

## Words
- Short sentences, everyday words. A radio word is explained where it first appears.
- A message says what happened and what to do next. It doesn't blame.
- A warning is one plain sentence. It doesn't lock anything.
- The course says how sure it is. A guess by a program is called a guess.

## How it is checked
- `make render-check` measures the screens in a real browser at 800 × 480.
- Tests hold the smallest type size, the contrast in all three themes and the length of the texts.
- Whether it is pleasant and clear, a person decides, on the device.

## Open
- Screens with only words are mostly empty below the text. Whether a small drawing belongs there is not decided.
- No rule is set yet for drawings and motion.
