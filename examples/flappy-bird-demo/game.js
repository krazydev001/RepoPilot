const canvas = document.getElementById("game");
const ctx = canvas.getContext("2d");

const GRAVITY = 0.25;
const FLAP = -5.2;
const PIPE_WIDTH = 60;
const PIPE_GAP_START = 140;
let score = 0;
let level = 1;

const bird = { x: 90, y: 300, velocity: 0, size: 24 };
let pipes = [];
let frame = 0;

function pipeGap() {
  return PIPE_GAP_START + level * 10;
}

canvas.addEventListener("click", flap);
window.addEventListener("keydown", (event) => {
  if (event.code === "Space") {
    event.preventDefault();
    flap();
  }
});

function flap() {
  bird.velocity = FLAP;
}

function reset() {
  bird.y = 300;
  bird.velocity = 0;
  pipes = [];
  score = 0;
  level = 1;
  frame = 0;
}

function update() {
  bird.velocity += GRAVITY;
  bird.y += bird.velocity;

  if (frame % 90 === 0) {
    const gap = pipeGap();
    const top = Math.random() * (canvas.height - gap - 120) + 20;
    pipes.push({ x: canvas.width, top, gap, scored: false });
  }

  pipes = pipes.filter((pipe) => {
    pipe.x -= 2.5;
    if (!pipe.scored && pipe.x + PIPE_WIDTH < bird.x) {
      pipe.scored = true;
      score += 1;
      level = Math.floor(score / 5) + 1;
    }
    return pipe.x + PIPE_WIDTH > 0;
  });

  const hit = pipes.some(
    (pipe) =>
      bird.x + bird.size > pipe.x &&
      bird.x - bird.size < pipe.x + PIPE_WIDTH &&
      (bird.y - bird.size < pipe.top || bird.y + bird.size > pipe.top + pipe.gap)
  );
  if (hit || bird.y < 0 || bird.y > canvas.height) reset();
  frame += 1;
}

function draw() {
  ctx.fillStyle = "#70c5ce";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  ctx.fillStyle = "#228b22";
  for (const pipe of pipes) {
    ctx.fillRect(pipe.x, 0, PIPE_WIDTH, pipe.top);
    ctx.fillRect(pipe.x, pipe.top + pipe.gap, PIPE_WIDTH, canvas.height);
  }

  ctx.fillStyle = "#ffd93d";
  ctx.beginPath();
  ctx.arc(bird.x, bird.y, bird.size, 0, Math.PI * 2);
  ctx.fill();

  ctx.fillStyle = "#fff";
  ctx.font = "24px sans-serif";
  ctx.fillText(`Score: ${score}`, 12, 32);
}

function loop() {
  update();
  draw();
  requestAnimationFrame(loop);
}

reset();
loop();
