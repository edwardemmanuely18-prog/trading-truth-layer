"use client";

import { useEffect } from "react";

type PaddleInitializeOptions = {
  token: string;
};

type PaddleSdk = {
  Initialize(options: PaddleInitializeOptions): void;
};

declare global {
  interface Window {
    Paddle?: PaddleSdk;
  }
}

export default function PaddleLoader() {
  useEffect(() => {
    const clientToken =
      process.env.NEXT_PUBLIC_PADDLE_CLIENT_TOKEN;

    if (!clientToken) {
      return;
    }

    const existing = document.querySelector(
      'script[src="https://cdn.paddle.com/paddle/v2/paddle.js"]'
    );

    if (existing) {
      initializePaddle(clientToken);
      return;
    }

    const script = document.createElement("script");

    script.src =
      "https://cdn.paddle.com/paddle/v2/paddle.js";

    script.async = true;

    script.onload = () => {
      initializePaddle(clientToken);
    };

    document.body.appendChild(script);

    return () => {
      document.body.removeChild(script);
    };
  }, []);

  return null;
}

function initializePaddle(
  clientToken: string
) {
  if (!window.Paddle) {
    console.error(
      "Paddle SDK failed to load."
    );
    return;
  }

  try {
    window.Paddle.Initialize({
      token: clientToken,
    });

    console.log(
      "Paddle initialized successfully."
    );

    // Hosted checkout flow.
    // No automatic Paddle overlay launch.
    
  } catch (err) {
    console.error(
      "Paddle initialization failed:",
      err
    );
  }
}