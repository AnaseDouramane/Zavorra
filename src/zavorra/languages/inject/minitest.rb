# frozen_string_literal: true

# Run only some tests, and tell how each ended and which one runs.
require 'json'
require 'set'
require 'minitest'

module ZavorraReport
  PLACE, WHEN = ARGV[ARGV.index('--') + 1, 2]
  ONLY = File.exist?("#{PLACE}.tests") ? File.readlines("#{PLACE}.tests", chomp: true).to_set : nil

  FROM = {} # a class, or a class and a method -> the test file that was there first

  module Some
    def inherited(other)
      super
      FROM[other] = $zv_file
    end

    def method_added(name)
      super
      FROM[[self, name.to_s]] = $zv_file
    end

    def runnable_methods
      ONLY.nil? ? super : super.select { |name| ONLY.include?("#{self}##{name}") }
    end
  end

  def run
    test = "#{self.class}##{name}"
    file = FROM[[self.class, name.to_s]] || FROM[self.class] || method(name).source_location&.first
    file = File.expand_path(file || '')
    Thread.main[:zv_test] = "#{file}\t#{test}"
    result = super
    status = result.skipped? ? 'skipped' : result.passed? ? 'passed' : 'failed'
    line = JSON.generate([file, test, status, result.time || 0])
    File.open(PLACE, 'a') { |out| out.puts(line) }
    exit!(1) if status == 'failed' && WHEN == 'stop'
    result
  ensure
    Thread.main[:zv_test] = nil
  end
end
Minitest::Test.prepend(ZavorraReport)
Minitest::Test.singleton_class.prepend(ZavorraReport::Some)
