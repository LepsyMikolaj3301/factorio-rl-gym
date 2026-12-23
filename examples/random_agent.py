"""Run a random agent and report the speed. Start a server first: factorio-rl-gym start"""

import argparse
import time

import gymnasium

import factorio_rl_gym  # noqa: F401  (registers the environments)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=10_000)
    parser.add_argument("--port", type=int, default=27000)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    env = gymnasium.make("factorio-rl-gym/IronPlates-v0", port=args.port)
    env.reset(seed=args.seed)
    env.action_space.seed(args.seed)
    episodes, total_reward = 0, 0.0
    started = time.perf_counter()
    for _ in range(args.steps):
        _, reward, terminated, truncated, _ = env.step(env.action_space.sample())
        total_reward += float(reward)
        if terminated or truncated:
            episodes += 1
            env.reset()
    elapsed = time.perf_counter() - started
    env.close()
    print(f"{args.steps / elapsed:.0f} steps/s, {episodes} episodes, reward {total_reward:.2f}")


if __name__ == "__main__":
    main()
