"""Render the full-body camera preview."""

from motion_music.camera.body import POSE_CONNECTIONS


def draw_body(pygame, screen, pose, rgb):
    bounds = screen.get_rect()
    screen.fill((0, 0, 0))

    if rgb is not None:
        height, width = rgb.shape[:2]
        view = pygame.Rect(0, 0, width, height).fit(bounds)
        view.center = bounds.center
        source = pygame.image.frombuffer(rgb.tobytes(), (width, height), 'RGB')
        screen.blit(pygame.transform.smoothscale(source, view.size), view)
    elif pose is not None:
        # The simulated performance has pose landmarks in place of a camera frame.
        view = pygame.Rect(0, 0, round(480 * pose.aspect), 480).fit(bounds)
        view.center = bounds.center
        points = [(view.left + round(point[0] * view.width), view.top + round(point[1] * view.height))
                  if point is not None else None for point in pose.points]
        mint = (105, 235, 192)
        for a, b in POSE_CONNECTIONS:
            if points[a] is not None and points[b] is not None:
                pygame.draw.line(screen, mint, points[a], points[b], 3)
        for point in points:
            if point is not None:
                pygame.draw.circle(screen, mint, point, 4)

    pygame.display.flip()
