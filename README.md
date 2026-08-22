# Kenya Population Analysis

## Project description

## Public health context

## Setup

## Usage

## Data sources , assumptions and decisions
## Assumptions and decisions

The GADM level 2 file is described as counties in the brief, but it
actually contains 300 constituencies, and the NAME_2 field holds
numeric codes rather than names. Counties sit in NAME_1. I decided to
dissolve the level 2 units up to level 1 to get the 47 counties the
output asks for.

The brief says unconstrained in the text but points at the
constrained folder in the path. I used constrained, since the path is
specific. Note that ua in the folder name means UN adjusted, not
unconstrained, which is probably where the confusion comes from.

WorldPop splits the under fives into two bands, 00 for the first year
of life and 01 for ages one to four. Children under five is the sum
of both. Taking a single band would miss every infant.

I only downloaded the male and female rasters. The t files were
the two added together, so I derive totals instead of downloading
another 100 files  therefore saving on memory storage


## Validation and known issues
