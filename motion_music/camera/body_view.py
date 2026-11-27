"""Render the camera preview and optional follow-along cues."""

from motion_music.camera.body import POSE_CONNECTIONS, demo_pose
from motion_music.camera.flow import STEP_FLASH_TIME
from motion_music.camera.practice import PRACTICE_PHRASE


def draw_pose(pygame, surface, pose, bounds):
    view = pygame.Rect(0, 0, round(480 * pose.aspect), 480).fit(bounds)
    view.center = bounds.center
    points = [(view.left + round(point[0] * view.width), view.top + round(point[1] * view.height))
              if point is not None else None for point in pose.points]
    mint = (105, 235, 192)
    for a, b in POSE_CONNECTIONS:
        if points[a] is not None and points[b] is not None:
            pygame.draw.line(surface, mint, points[a], points[b], 3)
    for point in points:
        if point is not None:
            pygame.draw.circle(surface, mint, point, 4)

    return view


def draw_step(pygame, screen, view, hit, now):
    progress = (now - hit.time) / STEP_FLASH_TIME
    if not 0. <= progress < 1.:
        return
    strength = (hit.velocity - 66) / 40.
    tint = {48: (112, 255, 182), 43: (84, 207, 255), 36: (255, 194, 97)}[hit.note]
    fade = (1. - progress) ** .75
    scale = view.height / 650.
    stroke = max(2, round((4 + 4 * strength) * scale))
    ring = max(3, round((17 + 45 * progress + 9 * strength) * scale))
    points = [(round(x * view.width), round(y * view.height)) for x, y in hit.leg]
    foot = points[-1]
    overlay = pygame.Surface(view.size, pygame.SRCALPHA)
    ink = (*tint, round(235 * fade))
    outline = (5, 13, 20, round(220 * fade))

    if len(points) > 1:
        pygame.draw.lines(overlay, outline, False, points, stroke + 3)
        pygame.draw.lines(overlay, ink, False, points, stroke)
    pygame.draw.circle(overlay, outline, foot, ring + 2, stroke + 2)
    pygame.draw.circle(overlay, ink, foot, ring, stroke)
    pygame.draw.circle(overlay, (255, 255, 255, round(235 * fade)), foot, max(3, stroke))
    screen.blit(overlay, view.topleft)


def draw_practice(pygame, screen, guide, now, fonts, paused):
    title, font, small = fonts
    panel = pygame.Surface((590, 150), pygame.SRCALPHA)
    pygame.draw.rect(panel, (17, 26, 33, 233), panel.get_rect(), border_radius=14)
    mint, white, muted = (105, 235, 192), (246, 249, 247), (186, 199, 206)

    def text(label, face, color, y):
        panel.blit(face.render(label, True, color), (133, y))

    cue = guide.current
    if paused:
        heading = 'Paused · Space to restart'
    elif guide.completed_phrase:
        heading = 'Phrase complete · Ready to repeat'
    else:
        heading = f'Move {guide.index + 1} of {len(PRACTICE_PHRASE)}'
        if now - guide.last_completed_at < .72:
            heading = f'Move complete · {heading}'
    preview = demo_pose(cue.preview_time(now))
    draw_pose(pygame, panel, preview, pygame.Rect(4, 7, 126, 136))
    text(heading, small, mint, 16)
    text(cue.name, title, white, 40)
    text(cue.instruction, small, white, 87)
    text(f'Next · {guide.upcoming.name}', font, muted, 115)
    screen.blit(panel, (24, screen.get_height() - panel.get_height() - 24))


def draw_body(pygame, screen, pose, rgb, *, practice=None, step=None, now=0., fonts=None, paused=False):
    bounds = screen.get_rect()
    screen.fill((0, 0, 0))
    view = None

    if rgb is not None:
        height, width = rgb.shape[:2]
        view = pygame.Rect(0, 0, width, height).fit(bounds)
        view.center = bounds.center
        source = pygame.image.frombuffer(rgb.tobytes(), (width, height), 'RGB')
        screen.blit(pygame.transform.smoothscale(source, view.size), view)
    elif pose is not None:
        view = draw_pose(pygame, screen, pose, bounds)
    if step is not None and view is not None:
        draw_step(pygame, screen, view, step, now)
    if practice is not None:
        draw_practice(pygame, screen, practice, now, fonts, paused)

    pygame.display.flip()
