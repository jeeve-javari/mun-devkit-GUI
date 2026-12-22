/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * The sonar itself: what it knows and how it is drawn. No screen, no panel,
 * no clock and no input device in here, so that it plays the same wherever
 * it is shown, and can be tried by a test.
 *
 * Time moves in steps of SONAR_STEP seconds (sonar_step), however often a
 * picture is drawn: what is detected never depends on which pictures were
 * shown, or on whether there is a panel at all.
 */
#ifndef SONAR_H
#define SONAR_H

#include <stdint.h>

#define SONAR_WIDTH 256
#define SONAR_HEIGHT 64
#define SONAR_STEPS_A_SECOND 60
#define SONAR_STEP (1.0 / SONAR_STEPS_A_SECOND)
#define SONAR_CENTRE_X 128 /* the ship, at the bottom of the picture */
#define SONAR_CENTRE_Y 63
#define SONAR_RANGE 58          /* pixels from the ship to the outer ring */
#define SONAR_METRES_A_PIXEL 5  /* so the outer ring is 290 m away */
#define SONAR_SWEEP_STEPS 144   /* the beam from one side to the other: 2.4 s */
#define SONAR_PING_SPEED 80.0   /* pixels a second */
#define SONAR_PING_END 70.0     /* a ping is over once it is this wide */
#define SONAR_BEAM_MEMORY 2.2   /* seconds a contact stays visible after the beam passed */
#define SONAR_PING_MEMORY 1.6   /* and after a ping crossed it */
#define SONAR_PINGS 6           /* pings in the water at once */
#define SONAR_CONTACTS 8

struct sonar_contact {
    double bearing; /* radians: 0 to the right, pi/2 ahead, pi to the left */
    double range;   /* pixels from the ship */
    double speed;   /* pixels a second along its bearing; negative comes closer */
    double seen;    /* 1 when just detected, falling to 0 as it is forgotten */
    double fading;  /* how much `seen` falls a second */
};

struct sonar {
    double beam;           /* radians, between 0 and pi */
    int beam_direction;    /* +1 towards the left, -1 back */
    double pings[SONAR_PINGS]; /* each ping's radius in pixels; negative: not in the water */
    struct sonar_contact contacts[SONAR_CONTACTS];
    int contact_count;
    unsigned long steps;
};

/* A sonar with no contact and the beam at the right. */
void sonar_start(struct sonar *sonar);

/* Adds a contact; its index, or -1 when there is no room or it is out of range. */
int sonar_add(struct sonar *sonar, double bearing, double range, double speed);

/* Sends a ping. 1 if it went, 0 if SONAR_PINGS are already in the water. */
int sonar_ping(struct sonar *sonar);

/* One step of SONAR_STEP seconds. Returns the contacts a ping reached in
 * this step, one bit each (bit n: contact n). */
unsigned sonar_step(struct sonar *sonar);

/* Metres to the nearest contact that is visible now, or -1 when none is. */
int sonar_nearest_metres(const struct sonar *sonar);

/* How many pings are in the water. */
int sonar_pings_out(const struct sonar *sonar);

/* The picture: SONAR_WIDTH x SONAR_HEIGHT bytes, row by row, 0 dark to 255 full. */
void sonar_draw(const struct sonar *sonar, uint8_t *picture);

#endif
